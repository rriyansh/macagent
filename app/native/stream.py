"""Private, bounded SSE for a locally approved single macOS window."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from collections.abc import AsyncIterator, Callable
from time import monotonic

from .backend import NativeBackend, NativeError, Window

JPEG_LIMIT = 300_000
FRAME_SECONDS = 0.5
STREAM_SECONDS = 35


def event(kind: str, payload: dict) -> str:
    return f"event: {kind}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n"


async def frames(backend: NativeBackend, approved: Callable[[], Window], connected,
                 *, duration: float = STREAM_SECONDS, interval: float = FRAME_SECONDS) -> AsyncIterator[str]:
    deadline = monotonic() + duration
    previous = None
    last_send = monotonic()
    while monotonic() < deadline and await connected():
        window = approved()
        raw = await asyncio.to_thread(backend.capture_window, window)
        if approved() != window or not await connected():
            return
        if not 4 <= len(raw) <= JPEG_LIMIT or not raw.startswith(b"\xff\xd8") or not raw.endswith(b"\xff\xd9"):
            raise NativeError("native_frame_rejected")
        digest = hashlib.sha256(raw).digest()
        if digest != previous:
            previous = digest
            last_send = monotonic()
            yield event("frame", {"data": base64.b64encode(raw).decode("ascii"), "backend": backend.name})
        elif monotonic() - last_send >= 5:
            last_send = monotonic()
            yield ": keepalive\n\n"
        await asyncio.sleep(interval)
    yield event("done", {"reason": "native_stream_ended"})
