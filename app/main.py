from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import heapq
import hmac
import json
import os
import shutil
import secrets
import time
from typing import AsyncIterator, Any

from fastapi import Depends, FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import Agent, SessionStore
from .config import ROOT, settings
from .llm import ollama, classify_intent
from .mcp_bridge import mcp_bridge
from .ollama_readiness import WARM_LIMIT_MS, WarmResult, fast_model_loaded, local_model_status, warm_fast_model, warm_model
from .run_control import CURRENT_DESKTOP_RUN, DesktopRun, task_permit
from .safety import PENDING_TTL, ToolError, invalidate_run_reviews, resolve_confirmation, resolve_safe
from .tools.browser import BROWSER
from .engine.session_controller import SessionController as _SessionController

async def _noop_dispatch(action, args):  # pragma: no cover - matrix only
    return None

permission_controller = _SessionController("startup", _noop_dispatch)
from .onboarding import OnboardingFlow as _OnboardingFlow, OnboardingError as _OnboardingError
onboarding_flow = _OnboardingFlow()

WEB = ROOT / "web"
agent = Agent()
sessions = SessionStore()
run_lock = asyncio.Semaphore(2)
_fails: dict[str, tuple[int, float]] = {}
_desktop_runs: dict[tuple[str, str], DesktopRun] = {}


class PriorityRequestQueue:
    """Priority queue with shared semaphore for max-concurrent LLM requests.
    P0 (priority 0) = quick actions; P1 (priority 1) = heavy reasoning.
    P0 items jump ahead of waiting P1 items in the heap.
    """

    def __init__(self, sem: asyncio.Semaphore):
        self._heap: list[tuple[int, int, asyncio.Future, Any]] = []
        self._seq = 0
        self._sem = sem
        self._draining = False

    async def submit(self, priority: int, coro) -> Any:
        fut: asyncio.Future = asyncio.get_event_loop().create_future()
        entry = (priority, self._seq, fut, coro)
        self._seq += 1
        heapq.heappush(self._heap, entry)
        if not self._draining:
            self._draining = True
            asyncio.create_task(self._drain())
        return await fut

    async def _drain(self):
        while self._heap:
            _, _, fut, coro = heapq.heappop(self._heap)
            if fut.cancelled():
                continue
            async with self._sem:
                if fut.cancelled():
                    continue
                try:
                    result = await coro()
                    if not fut.done():
                        fut.set_result(result)
                except BaseException as exc:
                    if not fut.done():
                        fut.set_exception(exc)
        self._draining = False


request_queue = PriorityRequestQueue(run_lock)


# --- Rate limiting ---
_TOOL_CALLS: dict[str, list[float]] = {}
_GLOBAL_CALLS: list[float] = []
TOOL_RATE_LIMIT = 30  # per tool per minute
GLOBAL_RATE_LIMIT = 100  # global per minute


def _rate_limit(ip: str, tool: str | None = None) -> bool:
    now = time.time()
    minute_ago = now - 60
    if tool:
        calls = _TOOL_CALLS.get(f"{ip}:{tool}", [])
        calls = [t for t in calls if t > minute_ago]
        if len(calls) >= TOOL_RATE_LIMIT:
            _TOOL_CALLS[f"{ip}:{tool}"] = calls
            return False
        calls.append(now)
        _TOOL_CALLS[f"{ip}:{tool}"] = calls
    calls = [t for t in _GLOBAL_CALLS if t > minute_ago]
    if len(calls) >= GLOBAL_RATE_LIMIT:
        _GLOBAL_CALLS[:] = calls
        return False
    calls.append(now)
    _GLOBAL_CALLS[:] = calls
    return True


async def _reaper() -> None:
    while True:
        await asyncio.sleep(60)
        await BROWSER.close_if_idle()


_reaper_task: asyncio.Task | None = None
_warm_task: asyncio.Task | None = None
_warm_result = WarmResult("not_run")


def _log_warm(model: str, result: WarmResult) -> None:
    model = "".join(c for c in model if c.isprintable())
    timing = f" in {result.latency_ms:.1f}ms" if result.latency_ms is not None else ""
    print(f"Model warm: {model}{timing} ({result.status})", flush=True)


async def _background_warm() -> None:
    global _warm_result
    try:
        _warm_result = await warm_fast_model()
        _log_warm(settings.ollama_fast_model, _warm_result)
        reasoning = settings.ollama_reasoning_model
        if settings.ollama_warm_reasoning and reasoning != settings.ollama_fast_model:
            _log_warm(reasoning, await warm_model(reasoning))
    except asyncio.CancelledError:
        _warm_result = WarmResult("cancelled")
        raise


async def _startup() -> None:
    global _reaper_task, _warm_task, _warm_result
    if settings.bind_host not in {"127.0.0.1", "::1", "localhost"}:
        raise RuntimeError("The full agent is loopback-only. Use the isolated phone companion for remote access.")
    if len(settings.token) < 12 or settings.token == "change-me":
        raise RuntimeError("Set a strong APP_TOKEN in .env (run ./setup.sh)")
    if os.getenv("SKYDIVE_PERMISSION_MATRIX", "off") == "on":
        # S15: preflight at startup; matrix exposed as UI state below.
        from .native.live_capture import _doctor_report
        permission_controller.startup_permission_matrix(
            await asyncio.to_thread(_doctor_report))
    if settings.enable_mcp:
        await mcp_bridge.initialize()
    _reaper_task = asyncio.create_task(_reaper())
    _warm_result = WarmResult("warming" if settings.ollama_warmup else "disabled")
    _warm_task = asyncio.create_task(_background_warm()) if settings.ollama_warmup else None


async def _shutdown() -> None:
    for task in (_warm_task, _reaper_task):
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
    await BROWSER.close()
    if settings.enable_mcp:
        await mcp_bridge.shutdown()


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Run startup checks/tasks, then shut them down cleanly."""
    await _startup()
    try:
        yield
    finally:
        await _shutdown()


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=_lifespan)


@app.middleware("http")
async def security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
    if (not request.client or request.client.host not in {"127.0.0.1", "::1"} or
        request.url.hostname not in {"localhost", "127.0.0.1", "::1"}):
        return JSONResponse({"error": "Desktop API is local-only; use the phone companion."}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob: data:; frame-src blob:; "
        "style-src 'self' 'unsafe-inline'; connect-src 'self'; object-src 'none'"
    )
    return response


@app.middleware("http")
async def _rate_limit_middleware(request: Request, call_next):
    ip = request.client.host if request.client else "unknown"
    if not _rate_limit(ip):
        from fastapi.responses import JSONResponse
        return JSONResponse({"error": "rate limited"}, status_code=429, headers={"Retry-After": "60"})
    return await call_next(request)


async def require_auth(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    fails, until = _fails.get(ip, (0, 0.0))
    if until > time.time():
        raise HTTPException(429, "Too many attempts, try later")
    supplied = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied.encode(), settings.token.encode()):
        fails += 1
        _fails[ip] = (fails, time.time() + 300 if fails >= 5 else 0.0)
        raise HTTPException(401, "Unauthorized")
    _fails.pop(ip, None)


class TaskRef(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    task_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str = Field(min_length=1, max_length=64)


    task_id: str | None = Field(default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class ResetIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)


class ConfirmIn(BaseModel):
    id: str = Field(min_length=1, max_length=32)
    approve: bool


class CommandIn(BaseModel):
    command: str = Field(min_length=1, max_length=4000)
    session_id: str = Field(min_length=1, max_length=64)



class OnboardingIn(BaseModel):
    name: str = ""
    enabled: bool = False
    mode: str = ""
    provider: str = ""
    api_key: str = ""
    base_url: str = "http://localhost:11434"
    model: str = ""


@app.get("/api/onboarding/state", dependencies=[Depends(require_auth)])
async def onboarding_state() -> dict[str, object]:
    return onboarding_flow.ui_state()


@app.post("/api/onboarding/permission", dependencies=[Depends(require_auth)])
async def onboarding_permission(body: OnboardingIn) -> dict[str, object]:
    try:
        return onboarding_flow.request_permission(body.name)
    except _OnboardingError as exc:
        return {"error": exc.code, "message": str(exc)}


@app.post("/api/onboarding/microphone", dependencies=[Depends(require_auth)])
async def onboarding_microphone(body: OnboardingIn) -> dict[str, object]:
    return onboarding_flow.set_microphone_enabled(body.enabled)


@app.get("/api/onboarding/codex", dependencies=[Depends(require_auth)])
async def onboarding_codex() -> dict[str, object]:
    return onboarding_flow.codex_status()


@app.post("/api/onboarding/local/models", dependencies=[Depends(require_auth)])
async def onboarding_local_models(body: OnboardingIn) -> dict[str, object]:
    try:
        return {"models": onboarding_flow.fetch_local_models(body.base_url)}
    except _OnboardingError as exc:
        return {"error": exc.code, "message": str(exc), "models": []}


@app.post("/api/onboarding/connect", dependencies=[Depends(require_auth)])
async def onboarding_connect(body: OnboardingIn) -> dict[str, object]:
    try:
        if body.mode == "chatgpt_plan":
            return onboarding_flow.connect_chatgpt_plan()
        if body.mode == "api_key":
            return onboarding_flow.connect_api_key(body.provider, body.api_key, body.model)
        if body.mode == "local":
            return onboarding_flow.connect_local(body.base_url, body.model)
        return {"error": "unknown_mode"}
    except _OnboardingError as exc:
        return {"error": exc.code, "message": str(exc), "connected": False}


@app.get("/api/permissions/matrix", dependencies=[Depends(require_auth)])
async def permissions_matrix() -> dict[str, object]:
    return {"permissions": permission_controller.permission_ui_state}


@app.get("/api/health")
async def health() -> dict[str, bool]:
    return {"ok": True}


def _filesystem_ready() -> dict[str, object]:
    checks: dict[str, object] = {}
    try:
        free_mib = shutil.disk_usage(settings.workspace).free // (1024 * 1024)
        checks.update(disk_space_mb=free_mib, disk_ok=free_mib > 500)
    except OSError:
        checks.update(disk_space_mb=None, disk_ok=False)
    try:
        from .safety import AUDIT_LOG_DIR
        AUDIT_LOG_DIR.mkdir(parents=True, exist_ok=True)
        checks["audit_log_writable"] = os.access(AUDIT_LOG_DIR, os.W_OK)
    except OSError:
        checks["audit_log_writable"] = False
    return checks


@app.get("/api/health/ready")
async def health_ready() -> dict[str, object]:
    (ollama_reachable, models), checks = await asyncio.gather(
        local_model_status(), asyncio.to_thread(_filesystem_ready)
    )
    installed = ollama_reachable and all(models.values())
    warm = _warm_result
    loaded = await fast_model_loaded() if installed and warm.status == "ready" else None
    checks.update(
        fast_model_loaded=loaded,
        ollama=installed, ollama_reachable=ollama_reachable, models=models,
        warm_status=warm.status, warm_latency_ms=warm.latency_ms, model_warm_ms=warm.latency_ms,
        warm_target_ms=WARM_LIMIT_MS,
    )
    ready = installed and checks["disk_ok"] and checks["audit_log_writable"]
    if not ready:
        status = "degraded"
    elif warm.status in {"not_run", "warming"}:
        status = "warming"
    elif warm.status in {"disabled", "disabled_keep_alive"} or (warm.status == "ready" and loaded is True):
        status = "ready"
    else:
        status = "degraded"
    return {"status": status, "checks": checks}


@app.get("/api/ping", dependencies=[Depends(require_auth)])
async def ping() -> dict[str, object]:
    return {"ok": True, "model": settings.model, "model_ready": await ollama.model_ready()}


def _prune_desktop_runs() -> None:
    now = time.monotonic()
    for key, run in list(_desktop_runs.items()):
        if run.finished_at is not None and now - run.finished_at > PENDING_TTL:
            _desktop_runs.pop(key, None)


@app.post("/api/chat/stop", dependencies=[Depends(require_auth)])
async def stop_chat(body: TaskRef) -> dict[str, str]:
    _prune_desktop_runs()
    run = _desktop_runs.get((body.session_id, body.task_id))
    if run is None:
        raise HTTPException(404, "Task not found")
    run.stop.set()
    invalidate_run_reviews(run)
    return {"status": "stopped" if run.finished_at is not None else "stop_requested"}


@app.post("/api/chat", dependencies=[Depends(require_auth)])
async def chat(body: ChatIn, request: Request) -> StreamingResponse:
    session = sessions.get(body.session_id)
    control = None
    key = None
    if body.task_id is not None:
        _prune_desktop_runs()
        key = (body.session_id, body.task_id)
        if key in _desktop_runs:
            raise HTTPException(409, "Task ID already exists")
        if len(_desktop_runs) >= 256:
            raise HTTPException(503, "Too many desktop tasks")
        control = _desktop_runs[key] = DesktopRun()

    def sse(event: dict[str, Any]) -> str:
        return f"data: {json.dumps(event)}\n\n"

    async def stream() -> AsyncIterator[str]:
        token = CURRENT_DESKTOP_RUN.set(control)
        awaiting_approval = False
        try:
            if control is not None:
                yield sse({"type": "task_accepted", "task_id": body.task_id})
            if run_lock.locked():
                yield sse({"type": "status", "text": "waiting for previous task..."})
            async with task_permit(run_lock, control) as granted:
                if granted:
                    gen = agent.run(session, body.message)
                    try:
                        async for event in gen:
                            if control is not None and control.stop.is_set():
                                break
                            if await request.is_disconnected():
                                break
                            if control is not None and control.stop.is_set():
                                break
                            if event["type"] in {"confirm", "awaiting_approval"}:
                                awaiting_approval = True
                            if event["type"] in {"final", "error"} and control is not None:
                                control.finished_at = time.monotonic()
                                if not awaiting_approval and key is not None:
                                    _desktop_runs.pop(key, None)
                            yield sse(event)
                            if event["type"] in {"final", "error"}:
                                yield sse({"type": "run_completed", "run_id": event["run_id"],
                                           "outcome": "awaiting_approval" if awaiting_approval and event["type"] == "final" else event["type"]})
                    finally:
                        await gen.aclose()
            if control is not None and control.stop.is_set():
                yield sse({"type": "task_stopped", "task_id": body.task_id})
            yield sse({"type": "done"})
        finally:
            CURRENT_DESKTOP_RUN.reset(token)
            if control is not None and key is not None:
                keep_review = awaiting_approval and control.finished_at is not None and not control.stop.is_set()
                if not keep_review:
                    invalidate_run_reviews(control)
                    _desktop_runs.pop(key, None)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@app.post("/api/command", dependencies=[Depends(require_auth)])
async def command(body: CommandIn) -> dict[str, object]:
    session = sessions.get(body.session_id)
    priority = 0 if classify_intent(body.command) == "fast" else 1

    async def run_cmd() -> dict[str, object]:
        final_text = error_text = ""
        awaiting_approval = False
        # The queue already owns exactly one permit from run_lock.
        async for event in agent.run(session, body.command):
            kind = event.get("type")
            if kind == "final":
                final_text = event.get("text", "")
            elif kind == "error":
                error_text = event.get("text") or "Command failed."
            elif kind in {"awaiting_approval", "confirm"}:
                awaiting_approval = True
        if error_text:
            return {"ok": False, "status": "error", "error": error_text, "output": ""}
        if awaiting_approval:
            return {"ok": False, "status": "awaiting_approval",
                    "output": "Action needs approval. Resubmit it from desktop chat to review and approve it."}
        if not final_text:
            return {"ok": False, "status": "error", "error": "No completed answer was returned.", "output": ""}
        return {"ok": True, "status": "completed", "output": final_text}

    try:
        result = await request_queue.submit(priority, run_cmd)
        return result
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "output": ""}


@app.post("/api/reset", dependencies=[Depends(require_auth)])
async def reset(body: ResetIn) -> dict[str, bool]:
    sessions.reset(body.session_id)
    return {"ok": True}


@app.post("/api/confirm", dependencies=[Depends(require_auth)])
async def confirm(body: ConfirmIn) -> dict[str, str]:
    return {"message": await resolve_confirmation(body.id, body.approve)}


class VoiceIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    task_id: str | None = Field(default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    transcript: str = Field(min_length=1, max_length=4000)
    is_final: bool = True


@app.post("/api/voice", dependencies=[Depends(require_auth)], response_model=None)
async def voice_input(body: VoiceIn, request: Request) -> StreamingResponse | JSONResponse:
    """Unified endpoint for voice input (partial or final). Switches to text mode on final."""
    if not settings.skydive_voice:
        return JSONResponse({"ok": False, "error": "skydive_voice_disabled"}, status_code=403)

    session = sessions.get(body.session_id)
    control = None
    key = None
    if body.task_id is not None:
        _prune_desktop_runs()
        key = (body.session_id, body.task_id)
        if key in _desktop_runs:
            raise HTTPException(409, "Task ID already exists")
        if len(_desktop_runs) >= 256:
            raise HTTPException(503, "Too many desktop tasks")
        control = _desktop_runs[key] = DesktopRun()

    def sse(event: dict[str, Any]) -> str:
        return f"data: {json.dumps(event)}\n\n"

    async def stream() -> AsyncIterator[str]:
        token = CURRENT_DESKTOP_RUN.set(control)
        awaiting_approval = False
        try:
            if control is not None:
                yield sse({"type": "task_accepted", "task_id": body.task_id})
            if run_lock.locked():
                yield sse({"type": "status", "text": "waiting for previous task..."})
            async with task_permit(run_lock, control) as granted:
                if granted:
                    # Inject voice transcript as user message
                    gen = agent.run(session, body.transcript)
                    try:
                        async for event in gen:
                            if control is not None and control.stop.is_set():
                                break
                            if await request.is_disconnected():
                                break
                            if control is not None and control.stop.is_set():
                                break
                            if event["type"] in {"confirm", "awaiting_approval"}:
                                awaiting_approval = True
                            if event["type"] in {"final", "error"} and control is not None:
                                control.finished_at = time.monotonic()
                                if not awaiting_approval and key is not None:
                                    _desktop_runs.pop(key, None)
                            yield sse(event)
                            if event["type"] in {"final", "error"}:
                                yield sse({"type": "run_completed", "run_id": event["run_id"],
                                           "outcome": "awaiting_approval" if awaiting_approval and event["type"] == "final" else event["type"]})
                    finally:
                        await gen.aclose()
            if control is not None and control.stop.is_set():
                yield sse({"type": "task_stopped", "task_id": body.task_id})
            yield sse({"type": "done"})
        finally:
            CURRENT_DESKTOP_RUN.reset(token)
            if control is not None and key is not None:
                keep_review = awaiting_approval and control.finished_at is not None and not control.stop.is_set()
                if not keep_review:
                    invalidate_run_reviews(control)
                    _desktop_runs.pop(key, None)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@app.get("/api/token", dependencies=[Depends(require_auth)])
async def get_token(request: Request) -> dict[str, object]:
    """Return masked token info; refresh=true regenerates and returns full token."""
    refresh = request.query_params.get("refresh", "false").lower() == "true"
    current = settings.token
    masked = current[:4] + "…" + current[-4:] if len(current) > 8 else "****"
    if refresh:
        new_token = secrets.token_hex(32)
        # Update .env file
        env_path = ROOT / ".env"
        lines = env_path.read_text().splitlines() if env_path.is_file() else []
        new_lines = []
        found = False
        for line in lines:
            if line.startswith("APP_TOKEN="):
                new_lines.append(f'APP_TOKEN={new_token}')
                found = True
            else:
                new_lines.append(line)
        if not found:
            new_lines.append(f'APP_TOKEN={new_token}')
        env_path.write_text("\n".join(new_lines) + "\n")
        # Update settings token
        settings.token = new_token  # type: ignore[assignment]
        return {"ok": True, "token": new_token, "message": "Token refreshed. Update your clients."}
    return {"ok": True, "token_masked": masked, "ttl_days": 30}


@app.post("/api/token/refresh", dependencies=[Depends(require_auth)])
async def refresh_token() -> dict[str, object]:
    """Generate a new access token and return it."""
    new_token = secrets.token_hex(32)
    env_path = ROOT / ".env"
    lines = env_path.read_text().splitlines() if env_path.is_file() else []
    new_lines = []
    found = False
    for line in lines:
        if line.startswith("APP_TOKEN="):
            new_lines.append(f'APP_TOKEN={new_token}')
            found = True
        else:
            new_lines.append(line)
    if not found:
        new_lines.append(f'APP_TOKEN={new_token}')
    env_path.write_text("\n".join(new_lines) + "\n")
    settings.token = new_token  # type: ignore[assignment]
    return {"ok": True, "token": new_token, "message": "Token refreshed. Print this — it won't be shown again."}


@app.post("/api/tools/refresh_apps", dependencies=[Depends(require_auth)])
async def refresh_apps_endpoint() -> dict[str, object]:
    from .tools.macapps import refresh_apps
    result = await refresh_apps({})
    return {"ok": True, "message": result}


@app.post("/api/tools/reload_workflows", dependencies=[Depends(require_auth)])
async def reload_workflows_endpoint() -> dict[str, object]:
    from .tools.macapps import reload_workflows
    result = await reload_workflows({})
    return {"ok": True, "message": result}


@app.get("/api/file", dependencies=[Depends(require_auth)])
async def get_file(path: str) -> FileResponse:
    try:
        p = resolve_safe(path)
    except ToolError as exc:
        raise HTTPException(403, str(exc)) from exc
    if not p.is_file():
        raise HTTPException(404, "not found")
    if p.stat().st_size > 100 * 1024 * 1024:
        raise HTTPException(413, "file too large")
    return FileResponse(p, filename=p.name, content_disposition_type="inline")


@app.post("/api/upload", dependencies=[Depends(require_auth)])
async def upload_file(request: Request) -> dict[str, object]:
    form = await request.form()
    upload_file = form.get("file")
    if not upload_file or not hasattr(upload_file, "filename"):
        raise HTTPException(400, "no file provided")
    dest = settings.downloads / upload_file.filename
    dest.parent.mkdir(parents=True, exist_ok=True)
    content = await upload_file.read()
    dest.write_bytes(content)
    return {"ok": True, "path": str(dest), "name": upload_file.filename, "size": len(content)}


app.mount("/", StaticFiles(directory=WEB, html=True), name="web")


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Catch all unhandled exceptions and return a typed error instead of a 500 traceback."""
    import traceback
    import logging
    logging.getLogger("macagent").error(f"Unhandled error: {exc}\n{traceback.format_exc()}")
    from fastapi.responses import JSONResponse
    return JSONResponse(
        {"ok": False, "error": f"{type(exc).__name__}: {str(exc)}", "error_type": "internal"},
        status_code=500,
    )
