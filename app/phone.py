"""Dedicated phone companion. Never import the general-purpose agent or tools."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import stat
import sys
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import ROOT, settings

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
MAX_FILE = 128 * 1024
TEXT_TYPES = {".txt", ".md", ".csv"}
BUNDLE = re.compile(r"[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)+")
TOKEN = re.compile(r"[a-f0-9]{64}")
CHAT_SLOTS = asyncio.Semaphore(2)
WRITE_LOCK = asyncio.Lock()


def _pair(request: Request) -> None:
    expected = os.getenv("PHONE_TOKEN", "")
    if not TOKEN.fullmatch(expected):
        raise HTTPException(503, "Configure a separate 64-character hexadecimal PHONE_TOKEN on the Mac.")
    supplied = request.headers.get("authorization", "")
    if not hmac.compare_digest(supplied.encode(), f"Bearer {expected}".encode()):
        raise HTTPException(401, "Pairing token required.")


def _apps() -> set[str]:
    return {item.strip() for item in os.getenv("PHONE_APPS", "").split(",") if BUNDLE.fullmatch(item.strip())}


def _workspace() -> Path:
    root = os.getenv("PHONE_WORKSPACE", "")
    if not root:
        raise HTTPException(503, "Set PHONE_WORKSPACE to a dedicated local folder.")
    chosen = Path(root).expanduser().resolve()
    # Require an explicit inscope folder, not a home or system directory.
    home = Path.home().resolve()
    if chosen == home or not chosen.is_relative_to(home) or not chosen.is_dir():
        raise HTTPException(503, "PHONE_WORKSPACE must be an existing dedicated folder under your home directory.")
    if any(part.startswith(".") or part == "Library" for part in chosen.relative_to(home).parts):
        raise HTTPException(503, "Choose a non-hidden workspace outside Library.")
    return chosen


def _filename(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,118}", name) or Path(name).suffix.lower() not in TEXT_TYPES:
        raise HTTPException(400, "Use a visible .txt, .md, or .csv file at the top level of the phone workspace.")
    return name


def _read(fd: int, name: str) -> tuple[bytes, os.stat_result]:
    try:
        child = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except OSError as error:
        raise HTTPException(404, "File not available.") from error
    with os.fdopen(child, "rb") as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_mode & 0o111:
            raise HTTPException(403, "Only regular non-executable files are permitted.")
        data = stream.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise HTTPException(413, "File exceeds 128 KiB.")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise HTTPException(415, "Only UTF-8 text is supported.") from error
    if b"\x00" in data:
        raise HTTPException(415, "Only UTF-8 text is supported.")
    return data, st


@app.middleware("http")
async def headers(request: Request, next_handler):
    response = await next_handler(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


class AppOpen(BaseModel):
    bundle: str = Field(min_length=3, max_length=140)


class Edit(BaseModel):
    name: str = Field(max_length=119)
    content: str = Field(max_length=MAX_FILE)
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    approved: bool


@app.get("/api/phone/apps", dependencies=[Depends(_pair)])
async def phone_apps():
    return {"apps": sorted(_apps())}


@app.post("/api/phone/open", dependencies=[Depends(_pair)])
async def phone_open(body: AppOpen):
    if body.bundle not in _apps():
        raise HTTPException(403, "App not on the Mac's allowlist.")
    if sys.platform != "darwin":
        raise HTTPException(501, "Opening Mac apps requires macOS.")
    proc = await asyncio.create_subprocess_exec(
        "/usr/bin/open", "-b", body.bundle,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        code = await asyncio.wait_for(proc.wait(), timeout=6)
    except TimeoutError as error:
        proc.kill()
        await proc.wait()
        raise HTTPException(504, "Opening the app timed out.") from error
    if code:
        raise HTTPException(404, "Could not open that Mac app.")
    return {"ok": True}


@app.get("/api/phone/file", dependencies=[Depends(_pair)])
def phone_file(name: str):
    name = _filename(name)
    fd = os.open(_workspace(), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        data, _ = _read(fd, name)
    finally:
        os.close(fd)
    return {"name": name, "content": data.decode(), "revision": hashlib.sha256(data).hexdigest()}


def _save(body: Edit, content: bytes) -> str:
    root = _workspace()
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temp = None
    try:
        original, st = _read(fd, body.name)
        if hashlib.sha256(original).hexdigest() != body.revision:
            raise HTTPException(409, "File changed on the Mac. Reopen it before saving.")
        temp = ".phone-" + os.urandom(12).hex()
        out_fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
        with os.fdopen(out_fd, "wb") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        current = os.stat(body.name, dir_fd=fd, follow_symlinks=False)
        if (current.st_ino, current.st_dev, current.st_mtime_ns, current.st_size) != (
            st.st_ino, st.st_dev, st.st_mtime_ns, st.st_size
        ):
            raise HTTPException(409, "File changed on the Mac. Reopen it before saving.")
        os.replace(temp, body.name, src_dir_fd=fd, dst_dir_fd=fd)
        temp = None
    finally:
        if temp is not None:
            os.unlink(temp, dir_fd=fd)
        os.close(fd)
    return hashlib.sha256(content).hexdigest()


@app.post("/api/phone/file", dependencies=[Depends(_pair)])
async def phone_save(body: Edit):
    if not body.approved:
        raise HTTPException(403, "Review and approve the replacement before saving.")
    _filename(body.name)
    data = body.content.encode()
    if len(data) > MAX_FILE or b"\x00" in data:
        raise HTTPException(413, "Text exceeds 128 KiB or includes a null character.")
    async with WRITE_LOCK:
        revision = await asyncio.to_thread(_save, body, data)
    return {"ok": True, "revision": revision}


class Turn(BaseModel):
    role: str = Field(pattern=r"^(user|assistant)$")
    content: str = Field(min_length=1, max_length=2000)


class PhoneChat(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[Turn] = Field(default_factory=list, max_length=6)


async def _text_stream(body: PhoneChat):
    # Chat cannot call tools, read files, or operate the Mac. No automatic cloud fallback.
    backend = os.getenv("PHONE_PROVIDER", "ollama").strip().lower()
    messages = [{"role": "system", "content": (
        "Answer concisely. You are a text-only assistant without app, file or command access."
    )}, *(turn.model_dump() for turn in body.history),
        {"role": "user", "content": body.message}]
    hdr = {}
    if backend == "ollama":
        url = "http://127.0.0.1:11434/api/chat"
        payload = {"model": settings.ollama_fast_model, "messages": messages, "stream": True,
                   "keep_alive": settings.ollama_keep_alive, "think": False,
                   "options": {"num_ctx": 4096, "num_predict": 512}}
    elif backend == "nvidia":
        key, model = os.getenv("NVIDIA_API_KEY"), os.getenv("NVIDIA_MODEL")
        if not key or not model:
            raise ValueError("Set NVIDIA_API_KEY and NVIDIA_MODEL on the Mac.")
        url = "https://integrate.api.nvidia.com/v1/chat/completions"
        hdr["Authorization"] = f"Bearer {key}"
        payload = {"model": model, "messages": messages, "stream": True, "max_tokens": 512}
    else:
        raise ValueError("PHONE_PROVIDER must be ollama or nvidia.")
    async with httpx.AsyncClient(timeout=httpx.Timeout(8, read=35), trust_env=False) as client:
        async with client.stream("POST", url, json=payload, headers=hdr) as response:
            response.raise_for_status()
            chars = 0
            async for line in response.aiter_lines():
                if backend == "nvidia":
                    if not line.startswith("data:"):
                        continue
                    line = line[5:].strip()
                    if line == "[DONE]":
                        break
                if not line:
                    continue
                if len(line) > 100_000:
                    raise ValueError("Provider sent a frame that was too large.")
                data = json.loads(line)
                if "error" in data:
                    raise ValueError("The configured provider could not complete the response.")
                if backend == "ollama":
                    text = data.get("message", {}).get("content")
                else:
                    choices = data.get("choices") or []
                    text = choices[0].get("delta", {}).get("content") if choices else None
                if isinstance(text, str) and text:
                    chars += len(text)
                    if chars > 16_000:
                        raise ValueError("The response exceeded the display limit.")
                    yield text


@app.get("/api/phone/status", dependencies=[Depends(_pair)])
async def phone_status():
    return {"provider": os.getenv("PHONE_PROVIDER", "ollama").strip().lower()}


@app.post("/api/phone/chat", dependencies=[Depends(_pair)])
async def phone_chat(body: PhoneChat):
    if CHAT_SLOTS.locked():
        raise HTTPException(429, "The Mac is busy. Try again shortly.")

    def event(**values):
        return "data: " + json.dumps(values, ensure_ascii=False) + "\n\n"

    async def stream():
        async with CHAT_SLOTS:
            try:
                async with asyncio.timeout(75):
                    async for text in _text_stream(body):
                        yield event(type="text", text=text)
            except (httpx.HTTPError, ValueError, TimeoutError):
                yield event(type="error", text="Model unavailable. Check the phone provider, model and credentials on the Mac.")
                return
        yield event(type="done")

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


def _web_root():
    return ROOT / "web" / "phone"


@app.get("/", include_in_schema=False)
async def home():
    return FileResponse(_web_root() / "index.html")


app.mount("/phone-static", StaticFiles(directory=_web_root()), name="phone-static")
