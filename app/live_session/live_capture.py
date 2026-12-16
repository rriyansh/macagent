"""Opt-in continuous capture pump for one exact, approved window.

No native source is selected here and no planner receives frames automatically.
Callers must inject an exact-window source that honors cancellation and checks
privacy before reading pixels. All processing and accounting stay in memory.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
import hashlib
from time import monotonic

from app.native.preview import ExactWindowSource, Frame, TARGETS
from app.native.share import Lease
from app.native.stream import JPEG_LIMIT

from .core import SessionDenied
from .parity_flags import ParityFlags


def capture_enabled() -> bool:
    return ParityFlags.read().capture


@dataclass(frozen=True)
class CaptureMetrics:
    first_frame_ms: int | None
    first_action_after_frame_ms: int | None
    dropped_frames: int
    unchanged_frames: int
    action_to_next_frame_ms: int | None
    fps_budget: int


class CapturePump:
    """Latest-frame-only buffer; capture runs while a caller awaits an action."""

    def __init__(self, source: ExactWindowSource | None, lease: Lease, *,
                 approved: Callable[[], Lease], connected: Callable[[], bool] = lambda: True,
                 clock: Callable[[], float] = monotonic):
        self._source = source
        self._lease = lease
        self._approved = approved
        self._connected = connected
        self._clock = clock
        self._queue: asyncio.Queue[Frame] = asyncio.Queue(maxsize=1)
        self._task: asyncio.Task[None] | None = None
        self._ready = asyncio.Event()
        self._stopped = False
        self._problem: str | None = None
        self._started = 0.0
        self._first_frame_ms: int | None = None
        self._first_frame_at: float | None = None
        self._first_action_after_frame_ms: int | None = None
        self._dropped = self._unchanged = 0
        self._action_started: float | None = None
        self._action_to_next_ms: int | None = None
        self._fps = 1

    def metrics(self) -> CaptureMetrics:
        return CaptureMetrics(self._first_frame_ms, self._first_action_after_frame_ms,
                              self._dropped, self._unchanged,
                              self._action_to_next_ms, self._fps)

    def mark_action_dispatched(self) -> None:
        if self._task is None or self._task.done() or self._stopped:
            return
        now = self._clock()
        self._action_started = now
        if self._first_frame_at is not None and self._first_action_after_frame_ms is None:
            self._first_action_after_frame_ms = round((now - self._first_frame_at) * 1000)

    def _check(self) -> None:
        try:
            connected = self._connected() is True
        except Exception:
            connected = False
        if not connected:
            raise SessionDenied("capture_disconnected")
        if not capture_enabled():
            raise SessionDenied("skydive_live_capture_disabled")
        if self._source is None or self._lease.window.bundle not in TARGETS:
            raise SessionDenied("frame_capture_blocked")
        try:
            valid = self._approved() == self._lease
        except Exception:
            valid = False
        if not valid:
            raise SessionDenied("capture_approval_changed")

    async def __aenter__(self) -> CapturePump:
        self._check()
        if self._task is not None or self._stopped:
            raise SessionDenied("capture_already_started")
        self._started = self._clock()
        self._task = asyncio.create_task(self._produce())
        return self

    async def __aexit__(self, *_ignored) -> None:
        await self.stop()

    async def stop(self) -> None:
        self._stopped = True
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        while not self._queue.empty():
            self._queue.get_nowait()
        self._ready.set()

    async def next_frame(self) -> Frame:
        if self._task is None:
            raise SessionDenied("capture_not_started")
        while True:
            await self._ready.wait()
            if self._problem:
                raise SessionDenied(self._problem)
            if self._stopped:
                raise SessionDenied("capture_stopped")
            self._check()
            try:
                frame = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                self._ready.clear()
                continue
            self._ready.clear()
            return frame

    async def _capture_checked(self, source: ExactWindowSource) -> Frame:
        window = self._lease.window

        async def read() -> Frame:
            async with asyncio.timeout(2):
                if not await source.safe_window(window):
                    raise SessionDenied("frame_capture_blocked")
                self._check()
                frame = await source.capture(window)
            async with asyncio.timeout(1):
                if not await source.safe_window(window):
                    raise SessionDenied("frame_capture_blocked")
            return frame

        # Cancel an in-flight operation as soon as transport or approval expires,
        # rather than waiting for the capture timeout before discarding its frame.
        task = asyncio.create_task(read())
        try:
            while not task.done():
                self._check()
                await asyncio.wait((task,), timeout=0.05)
            self._check()
            return task.result()
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _produce(self) -> None:
        source = self._source
        assert source is not None
        window = self._lease.window
        digest: bytes | None = None
        next_fps = 1
        try:
            while not self._stopped:
                self._check()
                frame = await self._capture_checked(source)
                raw = frame.jpeg
                if (frame.window != window or not 0 < frame.width <= 1280 or not 0 < frame.height <= 720
                        or not 4 <= len(raw) <= JPEG_LIMIT or not raw.startswith(b"\xff\xd8")
                        or not raw.endswith(b"\xff\xd9")):
                    raise SessionDenied("frame_capture_blocked")
                now = self._clock()
                key = hashlib.sha256(raw).digest()
                changed = key != digest
                if changed:
                    digest = key
                    if self._first_frame_ms is None:
                        self._first_frame_at = now
                        self._first_frame_ms = round((now - self._started) * 1000)
                    if self._action_started is not None:
                        self._action_to_next_ms = round((now - self._action_started) * 1000)
                        self._action_started = None
                    if self._queue.full():
                        self._queue.get_nowait()
                        self._dropped += 1
                    self._queue.put_nowait(frame)
                    self._ready.set()
                    next_fps = min(5, self._fps + 1)
                else:
                    self._unchanged += 1
                    next_fps = max(1, self._fps - 1)
                self._fps = next_fps
                until = self._clock() + 1 / next_fps
                while self._clock() < until:
                    await asyncio.sleep(min(0.1, max(0, until - self._clock())))
                    self._check()
        except SessionDenied as exc:
            self._problem = str(exc)
        except asyncio.CancelledError:
            raise
        except Exception:
            self._problem = "frame_capture_blocked"
        finally:
            while not self._queue.empty():
                self._queue.get_nowait()
            self._ready.set()
