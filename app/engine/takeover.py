"""Takeover pause - physical mouse/key pauses agent, input priority gate."""
from __future__ import annotations

import asyncio
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from ..native.backend import NativeError


def enabled() -> bool:
    return os.getenv("SKYDIVE_TAKEOVER", "off") == "on"


@dataclass
class TakeoverState:
    active: bool = False
    paused_at: float | None = None
    resumed_at: float | None = None
    user_events: list[tuple[float, str]] = field(default_factory=list)
    agent_paused: bool = False
    resume_confirmed: bool = False


class TakeoverMonitor:
    def __init__(self, session_id: str):
        self.session_id = session_id
        self.state = TakeoverState()
        self._lock = threading.RLock()
        self._monitor_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._callback: Callable[[], None] | None = None
        self._last_mouse_pos: tuple[int, int] | None = None

    def start(self, callback: Callable[[], None]) -> None:
        with self._lock:
            if self._monitor_thread and self._monitor_thread.is_alive():
                return
            self._callback = callback
            self._stop_event.clear()
            self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
            self._monitor_thread.start()

    def stop(self) -> None:
        with self._lock:
            self._stop_event.set()
            if self._monitor_thread:
                self._monitor_thread.join(timeout=1.0)
                self._monitor_thread = None

    def _monitor_loop(self) -> None:
        # In a real implementation, this would use Quartz event taps or CGEventTap
        # For mock/testing, we simulate with a simple loop
        while not self._stop_event.is_set():
            time.sleep(0.05)  # 20Hz polling
            # Real implementation would check for actual user input events
            # This is a placeholder for the mock

    def record_user_event(self, event_type: str) -> None:
        with self._lock:
            now = time.monotonic()
            self.state.user_events.append((now, event_type))
            del self.state.user_events[:-200]  # keep only recent events
            if not self.state.active:
                self.state.active = True
                self.state.paused_at = now
                self.state.agent_paused = True
                self.state.resume_confirmed = False
                if self._callback:
                    self._callback()

    def confirm_resume(self) -> bool:
        with self._lock:
            if not self.state.active or not self.state.agent_paused:
                return False
            self.state.resumed_at = time.monotonic()
            self.state.agent_paused = False
            self.state.resume_confirmed = True
            # Clear active so the next physical input is a fresh
            # takeover that pauses (and fires the callback) again;
            # leaving it set made every later takeover a no-op.
            self.state.active = False
            return True

    def is_paused(self) -> bool:
        with self._lock:
            return self.state.agent_paused

    def get_state(self) -> TakeoverState:
        with self._lock:
            return self.state

    def reset(self) -> None:
        with self._lock:
            self.state = TakeoverState()


class TakeoverRegistry:
    _monitors: dict[str, TakeoverMonitor] = {}
    _lock = threading.RLock()

    @classmethod
    def get(cls, session_id: str) -> TakeoverMonitor:
        with cls._lock:
            if session_id not in cls._monitors:
                cls._monitors[session_id] = create_takeover_monitor(session_id)
            return cls._monitors[session_id]

    @classmethod
    def remove(cls, session_id: str) -> None:
        with cls._lock:
            monitor = cls._monitors.pop(session_id, None)
            if monitor:
                monitor.stop()


class MockTakeoverMonitor(TakeoverMonitor):
    def __init__(self, session_id: str):
        super().__init__(session_id)
        self._simulated_events: list[tuple[float, str]] = []

    def simulate_mouse_move(self) -> None:
        self.record_user_event("mouse_move")

    def simulate_key_press(self) -> None:
        self.record_user_event("key_press")

    def simulate_scroll(self) -> None:
        self.record_user_event("scroll")


def create_takeover_monitor(session_id: str) -> TakeoverMonitor:
    if not enabled():
        raise NativeError("skydive_takeover_disabled")
    if os.getenv("SKYDIVE_TAKEOVER_BACKEND", "mock") == "mock":
        return MockTakeoverMonitor(session_id)
    return TakeoverMonitor(session_id)


# Integration with agent run control
async def check_takeover_pause(session_id: str) -> bool:
    """Check if agent should pause due to user takeover. Returns True if paused."""
    if not enabled():
        return False
    monitor = TakeoverRegistry.get(session_id)
    return monitor.is_paused()


async def wait_for_takeover_resume(session_id: str, timeout: float = 300.0) -> bool:
    """Wait for user to confirm resume after takeover. Returns True if resumed."""
    if not enabled():
        return True
    monitor = TakeoverRegistry.get(session_id)
    start = time.monotonic()
    while monitor.is_paused():
        if time.monotonic() - start > timeout:
            return False
        await asyncio.sleep(0.1)
    return True


async def handle_takeover(session_id: str, pause_callback: Callable[[], None]) -> None:
    """Handle takeover: pause agent, wait for user to stop and confirm resume."""
    if not enabled():
        return
    monitor = TakeoverRegistry.get(session_id)
    monitor.start(pause_callback)
    try:
        await wait_for_takeover_resume(session_id)
    finally:
        monitor.stop()
        TakeoverRegistry.remove(session_id)


if __name__ == "__main__":
    import sys
    async def main():
        monitor = create_takeover_monitor("test")
        if isinstance(monitor, MockTakeoverMonitor):
            print("Mock monitor created")
            monitor.simulate_mouse_move()
            print(f"Paused: {monitor.is_paused()}")
            monitor.confirm_resume()
            print(f"Resumed: {not monitor.is_paused()}")
    asyncio.run(main())
