"""Confirmation countdown - 3s cancellable before dangerous actions."""
from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Awaitable


async def _noop() -> None:
    """Default cancel callback: cancelling needs no follow-up action."""


def enabled() -> bool:
    return os.getenv("SKYDIVE_CONFIRM_COUNTDOWN", "off") == "on"


class CountdownAction(str, Enum):
    SEND = "send"
    POST = "post"
    PAY = "pay"
    DELETE = "delete"
    OVERWRITE = "overwrite"
    SUBMIT = "submit"
    CREDENTIALS = "credentials"


DANGEROUS_ACTIONS = {a.value for a in CountdownAction}


@dataclass
class CountdownState:
    active: bool = False
    action: str | None = None
    started_at: float | None = None
    cancelled: bool = False
    confirmed: bool = False
    task: asyncio.Task | None = None
    on_confirm: Callable[[], Awaitable[None]] | None = None
    on_cancel: Callable[[], Awaitable[None]] | None = None


class ConfirmationCountdown:
    def __init__(self, duration_seconds: float = 3.0):
        self.duration = duration_seconds
        self._state = CountdownState()
        self._lock = asyncio.Lock()

    async def start(self, action: str, on_confirm: Callable[[], Awaitable[None]],
                    on_cancel: Callable[[], Awaitable[None]]) -> bool:
        """Start countdown for a dangerous action. Returns True if confirmed, False if cancelled."""
        async with self._lock:
            if self._state.active:
                return False
            if action not in DANGEROUS_ACTIONS:
                proceed = True
            else:
                proceed = False
                self._state = CountdownState(
                    active=True,
                    action=action,
                    started_at=time.monotonic(),
                    on_confirm=on_confirm,
                    on_cancel=on_cancel,
                )
                self._state.task = asyncio.create_task(self._countdown(on_confirm))
        if proceed:
            # Not a dangerous action, proceed without countdown. The
            # callback runs outside the lock so it may re-enter safely.
            await on_confirm()
            return True
        return False  # Waiting for countdown or cancellation

    async def _countdown(self, on_confirm: Callable[[], Awaitable[None]]) -> None:
        try:
            await asyncio.sleep(self.duration)
        except asyncio.CancelledError:
            return
        async with self._lock:
            if not self._state.active or self._state.cancelled:
                return
            self._state.confirmed = True
            self._state.active = False
        await on_confirm()

    async def wait(self) -> bool:
        """Wait for the countdown to resolve; True only if it confirmed."""
        task = self._state.task
        if task is not None:
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                if not task.cancelled():
                    raise
        return self._state.confirmed

    async def cancel(self) -> bool:
        """Cancel the active countdown. Returns True if was active."""
        async with self._lock:
            if not self._state.active or self._state.cancelled or self._state.confirmed:
                return False
            self._state.cancelled = True
            self._state.active = False
            on_cancel = self._state.on_cancel
            task = self._state.task
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        if on_cancel:
            await on_cancel()
        return True

    async def confirm_now(self) -> bool:
        """Immediately confirm (skip remaining countdown). Returns True if was active."""
        async with self._lock:
            if not self._state.active or self._state.cancelled or self._state.confirmed:
                return False
            self._state.confirmed = True
            self._state.active = False
            on_confirm = self._state.on_confirm
            task = self._state.task
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        if on_confirm:
            await on_confirm()
        return True

    def is_active(self) -> bool:
        return self._state.active

    def get_remaining(self) -> float:
        if not self._state.active or self._state.started_at is None:
            return 0.0
        elapsed = time.monotonic() - self._state.started_at
        return max(0.0, self.duration - elapsed)

    def get_state(self) -> CountdownState:
        return self._state


class CountdownRegistry:
    _countdowns: dict[str, ConfirmationCountdown] = {}
    _lock = asyncio.Lock()

    @classmethod
    async def get(cls, session_id: str) -> ConfirmationCountdown:
        async with cls._lock:
            if session_id not in cls._countdowns:
                cls._countdowns[session_id] = ConfirmationCountdown()
            return cls._countdowns[session_id]

    @classmethod
    async def remove(cls, session_id: str) -> None:
        async with cls._lock:
            cls._countdowns.pop(session_id, None)


def is_dangerous_action(action: str) -> bool:
    return action in DANGEROUS_ACTIONS


async def run_with_countdown(session_id: str, action: str,
                             on_confirm: Callable[[], Awaitable[None]],
                             on_cancel: Callable[[], Awaitable[None]] | None = None) -> bool:
    """Run an action with countdown if it's a dangerous action.
    Returns True if action was confirmed and executed, False if cancelled or not dangerous."""
    if not enabled():
        await on_confirm()
        return True

    if not is_dangerous_action(action):
        await on_confirm()
        return True

    countdown = await CountdownRegistry.get(session_id)
    result = await countdown.start(action, on_confirm, on_cancel or _noop)
    
    if result:
        return True  # Non-dangerous or already confirmed
    
    return await countdown.wait()


if __name__ == "__main__":
    import sys
    async def main():
        countdown = ConfirmationCountdown(2.0)
        confirmed = []

        async def on_confirm():
            confirmed.append(True)

        async def on_cancel():
            confirmed.append(False)

        result = await countdown.start("delete", on_confirm, on_cancel)
        print(f"Started: {result}, active: {countdown.is_active()}")
        await asyncio.sleep(1.0)
        print(f"Remaining: {countdown.get_remaining():.1f}s")
        await countdown.cancel()
        print(f"Cancelled, active: {countdown.is_active()}")
        await asyncio.sleep(0.1)
        print(f"Confirmed: {confirmed}")

    asyncio.run(main())
