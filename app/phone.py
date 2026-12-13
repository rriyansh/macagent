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
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .config import ROOT, settings
from . import native
from .native import share as native_share, stream as native_stream
from .llm import ollama
from .phone_app_catalog import app_location, bundle_metadata, local_app_catalog, open_bundle
from . import audit, phone_actions, phone_activity, phone_clipboard, phone_quick, phone_shortcuts, phone_health, phone_notifications
from .phone_app_icons import phone_app_icon
from .phone_files import PREVIEW_TYPES, components, list_folder, open_directory
from .phone_status import running as native_app_running

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
MAX_FILE = 128 * 1024
MAX_CLIPBOARD_REQUEST = 6 * phone_clipboard.MAX_BYTES + 64
CLIPBOARD_SLOT = asyncio.Semaphore(1)
TEXT_TYPES = {".txt", ".md", ".csv"}
BUNDLE = re.compile(r"[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)+")
TOKEN = re.compile(r"[a-f0-9]{64}")
CHAT_SLOTS = asyncio.Semaphore(2)
HEALTH_SLOTS = asyncio.Semaphore(2)
HEALTH = phone_health.HealthSampler()
CATALOG_SLOTS = asyncio.Semaphore(2)
OLLAMA_BASE = "http://127.0.0.1:11434"
MAX_MODEL_CATALOG = 256 * 1024
MAX_MODEL_TAG = 256
MAX_PROVIDER_FRAME = 100_000
WRITE_LOCK = asyncio.Lock()
SHORTCUT_LOCK = asyncio.Lock()


def _pair(request: Request) -> None:
    expected = os.getenv("PHONE_TOKEN", "")
    if not TOKEN.fullmatch(expected):
        raise HTTPException(503, "Configure a separate 64-character hexadecimal PHONE_TOKEN on the Mac.")
    supplied = request.headers.get("authorization", "")
    if not hmac.compare_digest(supplied.encode(), f"Bearer {expected}".encode()):
        raise HTTPException(401, "Pairing token required.")


def _apps() -> set[str]:
    return {item.strip() for item in os.getenv("PHONE_APPS", "").split(",") if BUNDLE.fullmatch(item.strip())}


def _configured_launch_apps() -> set[str]:
    extra = os.getenv("PHONE_LAUNCH_APPS", "").split(",")
    return _apps() | {value for item in extra if (value := item.strip())
                      and len(value) <= 140 and BUNDLE.fullmatch(value)}


def _discover_launch_enabled() -> bool:
    return sys.platform == "darwin" and os.getenv("PHONE_LAUNCH_DISCOVERED", "").strip().lower() == "true"


def _launch_apps(discovered: tuple[tuple[str, str], ...] | None = None) -> set[str]:
    allowed = _configured_launch_apps()
    if _discover_launch_enabled():
        apps = local_app_catalog()[0] if discovered is None else discovered
        allowed.update(bundle for bundle, _ in apps)
    return allowed


def _launch_target(bundle: str) -> tuple[str, ...] | None:
    if not BUNDLE.fullmatch(bundle):
        return None
    if bundle in _configured_launch_apps():
        return ("-b", bundle)
    if not _discover_launch_enabled() or (location := app_location(bundle)) is None:
        return None
    # Recheck stale catalog entries and launch the inspected bundle, not a
    # different Launch Services registration sharing this identifier.
    try:
        fd = open_bundle(location)
        try:
            metadata = bundle_metadata(fd)
            if not metadata or metadata.get("CFBundleIdentifier") != bundle:
                return None
        finally:
            os.close(fd)
    except (OSError, ValueError):
        return None
    return (str(location.root.joinpath(*location.parts)),)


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
        "img-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


class AppOpen(BaseModel):
    bundle: str = Field(min_length=3, max_length=140)


class QuickAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str = Field(pattern=r"^[a-z-]{1,30}$")
    confirmed: bool = False


class AppAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bundle: str = Field(min_length=3, max_length=140)
    action_id: str = Field(pattern=r"^[a-z0-9-]{1,48}$")


class Edit(BaseModel):
    name: str = Field(max_length=119)
    content: str = Field(max_length=MAX_FILE)
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    approved: bool


@app.get("/api/phone/apps", dependencies=[Depends(_pair)])
def phone_apps():
    # The phone keeps this legacy list for the entire pairing session.
    # Dynamic apps come only from the refreshed catalogue to avoid ghost tiles.
    return {"apps": sorted(_configured_launch_apps())}


def _catalog(refresh: bool = False):
    discovered, truncated, cached = local_app_catalog(refresh=refresh)
    allowed = _launch_apps(discovered)
    return {
        "available": sys.platform == "darwin",
        "cached": cached,
        "truncated": truncated,
        "launch_mode": "discovered" if _discover_launch_enabled() else "allowlist",
        "apps": [{"bundle": bundle, "name": name, "launchable": bundle in allowed}
                 for bundle, name in discovered],
    }


@app.get("/api/phone/app-catalog", dependencies=[Depends(_pair)])
def phone_app_catalog():
    return _catalog()


@app.post("/api/phone/app-catalog/refresh", dependencies=[Depends(_pair)])
def phone_app_catalog_refresh():
    return _catalog(refresh=True)


@app.get("/api/phone/app-status", dependencies=[Depends(_pair)])
async def phone_app_status(bundle: str = Query(min_length=3, max_length=140)):
    if not await asyncio.to_thread(_launch_target, bundle):
        raise HTTPException(403, "App not on the Mac's launch list.")
    if sys.platform != "darwin":
        return {"bundle": bundle, "running": None}
    return {"bundle": bundle, "running": await native_app_running(bundle)}


@app.get("/api/phone/quick-actions", dependencies=[Depends(_pair)])
async def phone_quick_catalog():
    return {"actions": phone_quick.definitions() if sys.platform == "darwin" else []}


@app.post("/api/phone/quick-actions", dependencies=[Depends(_pair)])
async def phone_quick_run(body: QuickAction):
    selected = next((item for item in phone_quick.definitions() if item["id"] == body.action), None)
    if not selected:
        raise HTTPException(404, "Unknown quick action.")
    if sys.platform != "darwin":
        raise HTTPException(501, "Quick actions require macOS.")
    if selected["confirmation"] and not body.confirmed:
        raise HTTPException(409, "Confirm before putting the Mac to sleep.")
    started = time.monotonic()
    ok = False
    try:
        ok, message = await phone_quick.run(body.action)
        return {"ok": ok, "message": message}
    finally:
        try:
            await asyncio.to_thread(audit.record, "quick_" + body.action.replace("-", "_"),
                                    {}, "medium" if selected["confirmation"] else "low",
                                    ok, (time.monotonic() - started) * 1000, "phone")
        except OSError:
            pass


@app.get("/api/phone/actions", dependencies=[Depends(_pair)])
async def phone_action_catalog(bundle: str = Query(min_length=3, max_length=140)):
    if bundle not in _apps():
        raise HTTPException(403, "App not on the Mac's allowlist.")
    return {"actions": phone_actions.actions(bundle) if sys.platform == "darwin" else []}


@app.post("/api/phone/menu_action", dependencies=[Depends(_pair)])
@app.post("/api/phone/action", dependencies=[Depends(_pair)])
async def phone_action(body: AppAction, request: Request):
    start = time.monotonic()
    ok = False
    try:
        await asyncio.to_thread(audit.check_writable)
    except OSError as error:
        raise HTTPException(503, "Private audit log is unavailable; action did not run.") from error
    try:
        if body.bundle not in _apps():
            raise HTTPException(403, "App not on the Mac's allowlist.")
        if not any(item["id"] == body.action_id for item in phone_actions.actions(body.bundle)):
            raise HTTPException(404, "Action not supported for this app.")
        if sys.platform != "darwin":
            raise HTTPException(501, "Native menu actions require macOS.")
        if not await native_app_running(body.bundle):
            raise HTTPException(409, "Open the approved app on the Mac first.")
        result = await phone_actions.run(body.bundle, body.action_id)
        ok = result["ok"]
        return result
    finally:
        try:
            await asyncio.to_thread(audit.record, "app_action", body.model_dump(), "medium",
                                    ok, (time.monotonic() - start) * 1000, "phone")
        except OSError as error:
            raise HTTPException(503, "Audit write failed. Check the Mac before retrying.") from error

        if ok:
            phone_notifications.record(body.bundle, "action", phone_notifications.epoch(request.headers.get("authorization", "")), _apps())


@app.get("/api/phone/notifications/stream", dependencies=[Depends(_pair)])
async def phone_notification_stream(request: Request):
    site = request.headers.get("sec-fetch-site", "")
    origin = request.headers.get("origin")
    if site not in {"", "same-origin", "none"}:
        raise HTTPException(403, "Open notifications in the same MacAgent companion.")
    if origin is not None:
        try:
            parts = urlsplit(origin)
            valid_origin = (parts.netloc == request.url.netloc and parts.scheme == request.url.scheme
                            and not any((parts.username, parts.password, parts.path, parts.query, parts.fragment)))
        except ValueError:
            valid_origin = False
        if not valid_origin:
            raise HTTPException(403, "Open notifications in the same MacAgent companion.")
    def authorized() -> bool:
        try:
            _pair(request)
        except HTTPException:
            return False
        return True

    auth_epoch = phone_notifications.epoch(request.headers.get("authorization", ""))
    return phone_notifications.NotificationResponse(
        phone_notifications.stream(auth_epoch, _apps, authorized),
        media_type="text/event-stream", headers={"X-Accel-Buffering": "no"},
    )


class ShortcutRun(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=32, max_length=32, pattern=r"^[a-f0-9]{32}$")


@app.get("/api/phone/shortcuts", dependencies=[Depends(_pair)])
async def phone_shortcut_catalog():
    configured = phone_shortcuts.allowed()
    return {
        "shortcuts": [{"id": shortcut_id, "name": name} for shortcut_id, name in
                      sorted(configured.items(), key=lambda item: (item[1].casefold(), item[1]))],
        "available": bool(configured) and phone_shortcuts.available(),
    }


@app.post("/api/phone/shortcuts/run", dependencies=[Depends(_pair)])
async def phone_run_shortcut(body: ShortcutRun, request: Request):
    if request.headers.get("x-macagent-intent") != "run-shortcut":
        raise HTTPException(403, "Explicit shortcut action required.")
    name = phone_shortcuts.allowed().get(body.id)
    if name is None:
        raise HTTPException(403, "Shortcut not on the Mac's allowlist.")
    if not phone_shortcuts.available():
        raise HTTPException(503, "Native Shortcuts is unavailable on the Mac.")
    if SHORTCUT_LOCK.locked():
        raise HTTPException(429, "Another shortcut is running.")
    async with SHORTCUT_LOCK:
        start = time.monotonic()
        ok = False
        try:
            await asyncio.to_thread(audit.check_writable)
        except OSError:
            raise HTTPException(503, "Private audit log is unavailable; shortcut did not run.") from None
        try:
            ok = await phone_shortcuts.run(name)
            if not ok:
                raise HTTPException(502, "The Mac could not complete this shortcut.")
            return {"ok": True}
        except TimeoutError:
            raise HTTPException(504, "Shortcut timed out. Check the Mac before retrying.") from None
        except phone_shortcuts.ShortcutUnavailable:
            raise HTTPException(503, "Native Shortcuts is unavailable on the Mac.") from None
        finally:
            try:
                await asyncio.to_thread(audit.record, "shortcut_run", {"id": body.id}, "medium",
                                        ok, (time.monotonic() - start) * 1000, "phone")
            except OSError:
                raise HTTPException(503, "Audit write failed. Check the Mac before retrying.") from None


@app.get("/api/phone/audit", dependencies=[Depends(_pair)])
def phone_audit_history(page: int = Query(default=1, ge=1, le=10_000)):
    try:
        rows, more = audit.page(page)
    except OSError as error:
        raise HTTPException(503, "Private audit history is unavailable.") from error
    return {"events": rows, "page": page, "has_more": more}


@app.get("/api/phone/activity", dependencies=[Depends(_pair)])
def phone_launch_history():
    try:
        return {"events": phone_activity.recent()}
    except OSError as error:
        raise HTTPException(503, "Private activity history is unavailable.") from error


@app.get("/api/phone/icon/{bundle}", dependencies=[Depends(_pair)])
def phone_icon(bundle: str):
    if len(bundle) > 140 or not BUNDLE.fullmatch(bundle):
        raise HTTPException(400, "Invalid app identifier.")
    return Response(phone_app_icon(bundle), media_type="image/png")


@app.post("/api/phone/open", dependencies=[Depends(_pair)])
async def phone_open(body: AppOpen, request: Request):
    started = time.monotonic()
    result = "failed"
    try:
        target = await asyncio.to_thread(_launch_target, body.bundle)
        if target is None:
            result = "denied"
            raise HTTPException(403, "App not on the Mac's launch list.")
        if sys.platform != "darwin":
            result = "unavailable"
            raise HTTPException(501, "Opening Mac apps requires macOS.")
        try:
            proc = await asyncio.create_subprocess_exec(
                "/usr/bin/open", *target,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as error:
            raise HTTPException(503, "Mac app launcher is unavailable.") from error
        try:
            code = await asyncio.wait_for(proc.wait(), timeout=6)
        except (TimeoutError, asyncio.CancelledError) as error:
            cancelled = isinstance(error, asyncio.CancelledError)
            result = "cancelled" if cancelled else "timed_out"
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            await proc.wait()
            if cancelled:
                raise
            raise HTTPException(504, "Opening the app timed out.") from error
        if code:
            raise HTTPException(404, "Could not open that Mac app.")
        result = "opened"
        phone_notifications.record(body.bundle, "opened", phone_notifications.epoch(request.headers.get("authorization", "")), _apps())
        return {"ok": True}
    finally:
        duration = (time.monotonic() - started) * 1000
        try:
            await asyncio.to_thread(phone_activity.log_launch, body.bundle, result, duration)
        except OSError:
            # A non-writable audit file must not leak its path or the request.
            pass
        try:
            await asyncio.to_thread(audit.record, "app_open", {"bundle": body.bundle}, "low",
                                    result == "opened", duration, "phone")
        except OSError:
            pass


@app.get("/api/phone/files", dependencies=[Depends(_pair)])
def phone_files(directory: str = Query(default="", max_length=959)):
    return list_folder(_workspace(), directory)


@app.get("/api/phone/file", dependencies=[Depends(_pair)])
def phone_file(name: str = Query(max_length=959)):
    parts = components(name)
    if not parts or Path(parts[-1]).suffix.lower() not in PREVIEW_TYPES:
        raise HTTPException(400, "Choose a supported visible text file.")
    with open_directory(_workspace(), parts[:-1]) as fd:
        data, _ = _read(fd, parts[-1])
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
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=4000)
    history: list[Turn] = Field(default_factory=list, max_length=6)
    model: str | None = Field(default=None, min_length=1, max_length=MAX_MODEL_TAG)


def _phone_provider() -> str:
    return os.getenv("PHONE_PROVIDER", "ollama").strip().lower()


async def _installed_ollama_models() -> list[str]:
    if CATALOG_SLOTS.locked():
        raise HTTPException(429, "Model lookup is busy. Try again shortly.")
    try:
        async with CATALOG_SLOTS, asyncio.timeout(4):
            async with httpx.AsyncClient(timeout=3, trust_env=False, follow_redirects=False) as client:
                async with client.stream("GET", f"{OLLAMA_BASE}/api/tags") as response:
                    response.raise_for_status()
                    raw = bytearray()
                    async for chunk in response.aiter_bytes(chunk_size=8192):
                        if len(raw) + len(chunk) > MAX_MODEL_CATALOG:
                            raise ValueError("Model catalog exceeds the response limit.")
                        raw.extend(chunk)
            payload = json.loads(raw)
            models = payload.get("models") if isinstance(payload, dict) else None
            if not isinstance(models, list):
                raise ValueError("Invalid Ollama model catalog.")
            tags = set()
            for item in models:
                if not isinstance(item, dict) or item.get("remote_host") or item.get("remote_model"):
                    continue
                tag = item.get("name") or item.get("model")
                if (
                    isinstance(tag, str) and 1 <= len(tag) <= MAX_MODEL_TAG
                    and not tag.casefold().endswith(("-cloud", ":cloud"))
                    and all(char.isprintable() and not char.isspace() for char in tag)
                ):
                    tags.add(tag)
            return sorted(tags, key=lambda tag: (tag.casefold(), tag))
    except (httpx.HTTPError, ValueError, TimeoutError) as error:
        raise HTTPException(503, "Could not read Ollama's local models. Check Ollama on the Mac.") from error


async def _provider_frames(response: httpx.Response):
    pending = bytearray()
    async for chunk in response.aiter_bytes():
        for i, part in enumerate(chunk.split(b"\n")):
            if i:
                yield pending.decode("utf-8").rstrip("\r")
                pending.clear()
            if len(pending) + len(part) > MAX_PROVIDER_FRAME:
                raise ValueError("Provider sent a frame that was too large.")
            pending.extend(part)
    if pending:
        yield pending.decode("utf-8").rstrip("\r")


class _DisplayText:
    """Remove inline thinking even when an opening or closing tag is split."""
    _ASCII_FOLD = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")

    def __init__(self):
        self.pending = ""
        self.hidden = False

    def feed(self, chunk: str) -> str:
        self.pending += chunk
        output = []
        while self.pending:
            tag = "</think>" if self.hidden else "<think>"
            lower = self.pending.translate(self._ASCII_FOLD)
            index = lower.find(tag)
            if index >= 0:
                if not self.hidden:
                    output.append(self.pending[:index])
                self.pending = self.pending[index + len(tag):]
                self.hidden = not self.hidden
                continue
            keep = next((n for n in range(min(len(tag) - 1, len(lower)), 0, -1)
                         if lower.endswith(tag[:n])), 0)
            end = len(self.pending) - keep
            if not self.hidden:
                output.append(self.pending[:end])
            self.pending = self.pending[end:]
            break
        return "".join(output)


async def _text_stream(body: PhoneChat):
    # Chat cannot call tools, read files, or operate the Mac. No automatic cloud fallback.
    backend = _phone_provider()
    messages = [{"role": "system", "content": (
        "Answer concisely. You are a text-only assistant without app, file or command access."
    )}, *(turn.model_dump() for turn in body.history),
        {"role": "user", "content": body.message}]
    hdr = {}
    if backend == "ollama":
        url = f"{OLLAMA_BASE}/api/chat"
        payload = {"model": body.model or settings.ollama_fast_model, "messages": messages, "stream": True,
                   "keep_alive": ollama.keep_alive(), "think": False,
                   "options": ollama.generation_options(512)}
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
            display = _DisplayText()
            async for line in _provider_frames(response):
                if backend == "nvidia":
                    if not line.startswith("data:"):
                        continue
                    line = line[5:].strip()
                    if line == "[DONE]":
                        break
                if not line:
                    continue
                data = json.loads(line)
                if not isinstance(data, dict) or "error" in data:
                    raise ValueError("The configured provider could not complete the response.")
                if backend == "ollama":
                    message = data.get("message")
                    text = message.get("content") if isinstance(message, dict) else None
                else:
                    choices = data.get("choices") or []
                    choice = choices[0] if isinstance(choices, list) and choices else None
                    delta = choice.get("delta") if isinstance(choice, dict) else None
                    text = delta.get("content") if isinstance(delta, dict) else None
                if isinstance(text, str) and text:
                    chars += len(text)
                    if chars > 16_000:
                        raise ValueError("The response exceeded the display limit.")
                    visible = display.feed(text)
                    if visible:
                        yield visible
            if display.pending and not display.hidden:
                yield display.pending


def _clipboard_enabled() -> None:
    if not phone_clipboard.enabled():
        raise HTTPException(403, "Clipboard sharing is disabled on this Mac.")


async def _transfer_clipboard(direction: str, request: Request, value: bytes = b""):
    if CLIPBOARD_SLOT.locked():
        raise HTTPException(429, "Another clipboard transfer is in progress.")
    async with CLIPBOARD_SLOT:
        try:
            await asyncio.to_thread(audit.check_writable)
        except OSError as error:
            raise HTTPException(503, "Private audit is unavailable; no clipboard action was run.") from error
        started = time.perf_counter()
        ok = False
        try:
            result = await phone_clipboard.transfer(direction, request.is_disconnected, value)
            ok = True
            return result
        except phone_clipboard.TextTooLarge as error:
            raise HTTPException(413, "Clipboard text must be at most 10 KiB.") from error
        except phone_clipboard.InvalidText as error:
            raise HTTPException(415, "Only plain UTF-8 clipboard text is supported.") from error
        except phone_clipboard.ClientDisconnected as error:
            raise HTTPException(499, "Clipboard transfer cancelled.") from error
        except TimeoutError as error:
            raise HTTPException(504, "Clipboard transfer timed out.") from error
        except OSError as error:
            raise HTTPException(503, "The Mac clipboard is unavailable.") from error
        finally:
            try:
                await asyncio.to_thread(audit.record_action, "clipboard_" + direction, ok,
                                        (time.perf_counter() - started) * 1000)
            except OSError:
                if ok:
                    raise HTTPException(503, "Clipboard action completed, but private audit could not be written.")


@app.get("/api/phone/clipboard", dependencies=[Depends(_pair), Depends(_clipboard_enabled)])
async def phone_clipboard_pull(request: Request):
    return {"text": await _transfer_clipboard("pull", request)}


@app.post("/api/phone/clipboard", dependencies=[Depends(_pair), Depends(_clipboard_enabled)])
async def phone_clipboard_push(request: Request):
    content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if content_type != "application/json" or request.headers.get("content-encoding", "identity").lower() != "identity":
        raise HTTPException(415, "Send an uncompressed JSON object containing text.")
    raw = bytearray()
    async for chunk in request.stream():
        if len(chunk) > MAX_CLIPBOARD_REQUEST - len(raw):
            raise HTTPException(413, "Clipboard request is too large.")
        raw.extend(chunk)
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError) as error:
        raise HTTPException(422, "Send an object containing a plain text field.") from error
    if type(body) is not dict or set(body) != {"text"} or type(body["text"]) is not str:
        raise HTTPException(422, "Send an object containing a plain text field.")
    try:
        encoded = phone_clipboard.text_bytes(body["text"])
    except phone_clipboard.TextTooLarge as error:
        raise HTTPException(413, "Clipboard text must be at most 10 KiB.") from error
    except phone_clipboard.InvalidText as error:
        raise HTTPException(415, "Only plain UTF-8 clipboard text is supported.") from error
    await _transfer_clipboard("push", request, encoded)
    return {"ok": True}

@app.get("/api/phone/health_stream", dependencies=[Depends(_pair)])
async def phone_health_stream(request: Request) -> StreamingResponse:
    if HEALTH_SLOTS.locked():
        raise HTTPException(429, "Two health streams are already open. Close one before retrying.")
    await HEALTH_SLOTS.acquire()

    async def events():
        try:
            for _ in range(phone_health.MAX_SAMPLES):
                started = time.monotonic()
                if await request.is_disconnected():
                    return
                try:
                    _pair(request)
                except HTTPException:
                    # Revoked credentials cannot continue receiving samples.
                    return
                sample = await HEALTH.get(OLLAMA_BASE, _phone_provider())
                try:
                    _pair(request)
                except HTTPException:
                    return
                yield "data: " + json.dumps({"type": "health", **sample}, separators=(",", ":")) + "\n\n"
                await asyncio.sleep(max(0, phone_health.INTERVAL_SECONDS - (time.monotonic() - started)))
            yield 'data: {"type":"ended"}\n\n'
        finally:
            HEALTH_SLOTS.release()

    return StreamingResponse(events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


@app.get("/api/phone/status", dependencies=[Depends(_pair)])
async def phone_status(request: Request):
    status = {"provider": _phone_provider()}
    if native.enabled() and _native_tailscale(request):
        try:
            backend = native.get_backend()
            if backend.name == "macos":
                status["native_preview_apps"] = [bundle for bundle in native.APPS.values()
                                                 if bundle in _apps() and _allows_native(bundle)]
        except native.NativeError:
            pass
    if phone_clipboard.enabled():
        status["clipboard_enabled"] = True
    return status


@app.get("/api/phone/models", dependencies=[Depends(_pair)])
async def phone_models():
    if _phone_provider() != "ollama":
        return {"models": [], "default": None}
    models = await _installed_ollama_models()
    default = settings.ollama_fast_model if settings.ollama_fast_model in models else next(iter(models), None)
    return {"models": models, "default": default}


@app.post("/api/phone/chat", dependencies=[Depends(_pair)])
async def phone_chat(body: PhoneChat):
    if CHAT_SLOTS.locked():
        raise HTTPException(429, "The Mac is busy. Try again shortly.")
    if _phone_provider() == "ollama":
        models = await _installed_ollama_models()
        preferred = settings.ollama_fast_model
        selected = body.model or (preferred if preferred in models else next(iter(models), None))
        if selected not in models:
            raise HTTPException(422, "Select an installed Ollama model.")
        body = body.model_copy(update={"model": selected})
    elif body.model is not None:
        raise HTTPException(400, "Model selection is only available for local Ollama.")

    def event(**values):
        return "data: " + json.dumps(values, ensure_ascii=False) + "\n\n"

    async def stream():
        async with CHAT_SLOTS:
            yield event(type="status", stage="generating")
            try:
                async with asyncio.timeout(75):
                    async for text in _text_stream(body):
                        yield event(type="text", text=text)
            except (httpx.HTTPError, ValueError, TimeoutError):
                yield event(type="error", text="Model unavailable. Check the phone provider, model and credentials on the Mac.")
                return
        yield event(type="done")

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


def _allows_native(bundle: str) -> bool:
    try:
        return native.allowed_bundle(bundle) == bundle
    except native.NativeError:
        return False


def _native_tailscale(request: Request) -> bool:
    origin = os.getenv("NATIVE_TAILSCALE_ORIGIN", "").strip().rstrip("/")
    login = os.getenv("NATIVE_TAILSCALE_USER", "").strip()
    try:
        expect = urlsplit(origin)
        valid = (expect.scheme == "https" and expect.hostname is not None
                 and expect.hostname.endswith(".ts.net") and expect.username is None
                 and not expect.path and not expect.query and not expect.fragment
                 and origin == f"{request.url.scheme}://{request.url.netloc}")
    except ValueError:
        return False
    user = request.headers.get("tailscale-user-login", "")
    return (valid and bool(login) and hmac.compare_digest(user.encode(), login.encode())
            and request.headers.get("origin", origin) == origin
            and request.headers.get("sec-fetch-site", "none") in {"none", "same-origin", ""})


def _native_error(error: native.NativeError) -> HTTPException:
    if error.code == "native_app_not_allowed":
        status = 403
    elif error.code == "native_window_not_approved":
        status = 409
    else:
        status = 503
    detail = {"error": error.code}
    if error.action:
        detail["action"] = error.action
    return HTTPException(status, detail)


def _native_catalog(request: Request, refresh: bool = False) -> dict:
    if not native.enabled():
        raise _native_error(native.NativeError("native_disabled"))
    if not _native_tailscale(request):
        raise HTTPException(403, "Tailscale pairing required")
    try:
        native.get_backend()
    except native.NativeError as exc:
        raise _native_error(exc) from None
    catalogue = _catalog(refresh=refresh)
    # Discovery does not grant launch, Accessibility, or capture permission,
    # and this phone response never contains local filesystem paths.
    scoped_apps = _apps()
    for entry in catalogue["apps"]:
        entry["native_eligible"] = entry["bundle"] in scoped_apps and _allows_native(entry["bundle"])
    return catalogue


@app.get("/api/native/apps", dependencies=[Depends(_pair)])
def native_apps(request: Request):
    return _native_catalog(request)


@app.post("/api/native/apps/refresh", dependencies=[Depends(_pair)])
def native_apps_refresh(request: Request):
    return _native_catalog(request, refresh=True)


NATIVE_STREAM_SLOT = asyncio.Semaphore(1)


class _NativeStreamingResponse(StreamingResponse):
    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            # Also releases if the ASGI server rejects response.start before
            # the producer iterator is entered.
            NATIVE_STREAM_SLOT.release()


@app.get("/api/native/stream", dependencies=[Depends(_pair)])
async def native_window_stream(request: Request, app: str = Query(min_length=1, max_length=80)):
    if not native.enabled():
        raise _native_error(native.NativeError("native_disabled"))
    if not _native_tailscale(request):
        raise HTTPException(403, "Tailscale pairing required")
    try:
        bundle = native.allowed_bundle(app)
        if bundle not in _apps():
            raise native.NativeError("native_app_not_allowed")
        backend = native.get_backend()
        lease = native_share.read_lease(bundle)
    except native.NativeError as exc:
        raise _native_error(exc) from None
    if NATIVE_STREAM_SLOT.locked():
        raise HTTPException(409, "A native preview is already open.")
    await NATIVE_STREAM_SLOT.acquire()

    async def connected() -> bool:
        if not native.enabled() or not _native_tailscale(request) or bundle not in _apps():
            return False
        try:
            _pair(request)
            if native.allowed_bundle(app) != bundle:
                return False
        except (HTTPException, native.NativeError):
            return False
        return not await request.is_disconnected()

    def approved():
        if native_share.read_lease(bundle) != lease:
            raise native.NativeError("native_window_not_approved")
        return lease.window

    async def events():
        try:
            async for frame in native_stream.frames(backend, approved, connected):
                yield frame
        except native.NativeError as exc:
            # No credentials, app titles, element values, or raw captures in these events.
            if exc.code in {"native_paused", "native_window_changed", "native_tree_incomplete"}:
                try:
                    if native_share.read_lease(bundle) == lease:
                        await asyncio.to_thread(native_share.revoke)
                except (OSError, native.NativeError):
                    pass
            yield native_stream.event("paused", {"reason": exc.code})

    return _NativeStreamingResponse(events(), media_type="text/event-stream",
                             headers={"X-Accel-Buffering": "no"})


def _web_root():
    return ROOT / "web" / "phone"


@app.get("/", include_in_schema=False)
async def home():
    return FileResponse(_web_root() / "index.html")


app.mount("/phone-static", StaticFiles(directory=_web_root()), name="phone-static")
