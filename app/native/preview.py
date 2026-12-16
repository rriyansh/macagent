"""Fail-closed contract for a cancellable, exact-window desktop preview.

No production capture source is registered: the pinned upstream CLI does not
bind to a window ID. Do not adapt its process-wide frames into this contract.
"""
from __future__ import annotations

import asyncio
import base64
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
import hashlib
import os
from time import monotonic
from typing import Protocol

from app.engine.permission_preflight import permission_preflight
from .backend import NativeError, Window
from .share import Lease
from .stream import JPEG_LIMIT, event

TARGETS = frozenset(("ai.openskydive.fixture", "com.apple.finder",
                     "com.apple.Notes", "com.apple.TextEdit"))


def enabled() -> bool:
    return os.getenv("SKYDIVE_PREVIEW", "off") == "on"


@dataclass(frozen=True)
class Frame:
    window: Window
    jpeg: bytes
    width: int
    height: int


class ExactWindowSource(Protocol):
    async def safe_window(self, window: Window) -> bool:
        """Attest the exact window and its current non-sensitive state.

        Unknown or ambiguous state must be false; no pixels may be read here.
        """
    async def capture(self, window: Window) -> Frame:
        """Capture that exact window only. Cancellation must stop the source."""


async def _bounded_capture(source: ExactWindowSource, window: Window,
                           still_valid: Callable[[], Awaitable[bool]]) -> Frame | None:
    async def collect() -> Frame:
        async with asyncio.timeout(2):
            return await source.capture(window)

    task = asyncio.create_task(collect())
    try:
        while not task.done():
            if not await still_valid():
                return None
            await asyncio.wait((task,), timeout=0.1)
        try:
            return task.result() if await still_valid() else None
        except TimeoutError as exc:
            raise NativeError("frame_capture_blocked") from exc
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def preview_frames(
    source: ExactWindowSource | None, lease: Lease, *,
    approved: Callable[[], Lease], connected: Callable[[], Awaitable[bool]],
    doctor: str, audit: Callable[[str, dict], None], duration: float = 35.0,
) -> AsyncIterator[str]:
    if not enabled():
        raise NativeError("skydive_preview_disabled")
    if source is None or lease.window.bundle not in TARGETS:
        raise NativeError("frame_capture_blocked")
    _, error = permission_preflight(doctor, "preview", log=True)
    if error:
        raise NativeError(error)
    window = lease.window
    start = last_emit = monotonic()
    deadline = start + min(duration, 35.0)
    count = size = 0
    digest = None
    fps = 1

    async def ready() -> bool:
        return monotonic() < deadline and await connected() and approved() == lease

    def metadata() -> dict:
        return {"target_bundle": window.bundle, "fps": fps, "frames": count,
                "bytes": size, "duration_ms": round((monotonic() - start) * 1000)}

    if not await ready():
        return
    audit("start", metadata())
    try:
        while await ready():
            # Do not capture when secure-field state or window identity cannot be proven.
            if not await source.safe_window(window):
                raise NativeError("frame_capture_blocked")
            if not await ready():
                break
            frame = await _bounded_capture(source, window, ready)
            if frame is None:
                break
            raw = frame.jpeg
            valid = (frame.window == window and 0 < frame.width <= 1280
                     and 0 < frame.height <= 720 and 4 <= len(raw) <= JPEG_LIMIT
                     and raw.startswith(b"\xff\xd8") and raw.endswith(b"\xff\xd9"))
            if not valid or not await source.safe_window(window):
                raise NativeError("frame_capture_blocked")
            if not await ready():
                break
            current = hashlib.sha256(raw).digest()
            if current != digest:
                digest = current
                fps = min(5, fps + 1)
                count += 1
                size += len(raw)
                last_emit = monotonic()
                yield event("frame", {"data": base64.b64encode(raw).decode("ascii"),
                                      "backend": "skydive", "target": window.bundle, "fps": fps})
            else:
                fps = max(1, fps - 1)
                if monotonic() - last_emit >= 5:
                    last_emit = monotonic()
                    yield ": keepalive\n\n"
            # Poll the connection while waiting, not just when the next frame is due.
            until = min(monotonic() + 1 / fps, deadline)
            while monotonic() < until and await ready():
                await asyncio.sleep(min(0.1, max(0, until - monotonic())))
        yield event("done", {"reason": "native_stream_ended"})
    finally:
        audit("stop", metadata())
