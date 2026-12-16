"""Cooperative controls for one authenticated desktop chat task."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from time import monotonic
from typing import AsyncIterator


@dataclass(eq=False)
class DesktopRun:
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    finished_at: float | None = None


CURRENT_DESKTOP_RUN: ContextVar[DesktopRun | None] = ContextVar("desktop_run", default=None)


def stop_requested() -> bool:
    run = CURRENT_DESKTOP_RUN.get()
    return run is not None and run.stop.is_set()


@asynccontextmanager
async def task_permit(lock: asyncio.Semaphore, run: DesktopRun | None) -> AsyncIterator[bool]:
    if run is None:
        async with lock:
            yield True
        return
    if run.stop.is_set():
        yield False
        return

    acquire = asyncio.create_task(lock.acquire())
    stopping = asyncio.create_task(run.stop.wait())
    try:
        await asyncio.wait((acquire, stopping), return_when=asyncio.FIRST_COMPLETED)
        yield acquire.done() and not run.stop.is_set()
    finally:
        # Do not defer permit release behind an await in a cancelled scope.
        if acquire.done():
            if not acquire.cancelled() and acquire.result():
                lock.release()
        else:
            acquire.cancel()
        stopping.cancel()
