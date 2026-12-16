"""Desktop-only Phase 3 SSE wiring; no production capture provider at this pin."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse

from app import audit
from app.engine.permission_preflight import permission_preflight
from . import preview, share
from .backend import NativeError
from .stream import event

_SLOT = asyncio.Semaphore(1)


@dataclass(frozen=True)
class Session:
    source: preview.ExactWindowSource
    doctor: str


def exact_window_session() -> Session | None:
    # The pinned client's app filter cannot attest a specific window ID.
    # Do not fall back to app-wide capture, ScreenCaptureKit or the browser picker.
    return None


def local_request(request: Request) -> bool:
    return (
        request.client is not None and request.client.host in {"127.0.0.1", "::1"}
        and request.url.hostname in {"localhost", "127.0.0.1", "::1"}
        and not any(k == "forwarded" or k.startswith(("x-forwarded-", "tailscale-"))
                    for k in request.headers)
        and ("origin" not in request.headers or request.headers["origin"] ==
             f"{request.url.scheme}://{request.url.netloc}")
    )


class PreviewResponse(StreamingResponse):
    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            try:
                await self.body_iterator.aclose()
            finally:
                _SLOT.release()


async def stream(request: Request, bundle: str) -> StreamingResponse:
    if not preview.enabled():
        raise HTTPException(404, "skydive_preview_disabled")
    if not local_request(request):
        raise HTTPException(403, "skydive_preview_local_only")
    if bundle not in preview.TARGETS:
        raise HTTPException(403, "frame_capture_blocked")
    session = exact_window_session()
    if session is None:
        raise HTTPException(503, "frame_capture_blocked")
    _, error = permission_preflight(session.doctor, "preview")
    if error:
        raise HTTPException(403, error)
    try:
        lease = await asyncio.to_thread(share.read_lease, bundle)
        await asyncio.to_thread(audit.check_writable)
    except NativeError as exc:
        raise HTTPException(403, exc.code) from None
    except OSError:
        raise HTTPException(503, "skydive_audit_unavailable") from None
    if _SLOT.locked():
        raise HTTPException(409, "skydive_preview_busy")
    await _SLOT.acquire()

    async def connected() -> bool:
        return preview.enabled() and local_request(request) and not await request.is_disconnected()

    async def events():
        try:
            async for item in preview.preview_frames(
                session.source, lease, approved=lambda: share.read_lease(bundle), connected=connected,
                doctor=session.doctor, audit=audit.record_preview,
            ):
                yield item
        except NativeError as exc:
            yield event("paused", {"reason": exc.code})
        except OSError:
            yield event("paused", {"reason": "skydive_audit_unavailable"})

    return PreviewResponse(events(), media_type="text/event-stream",
                           headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
