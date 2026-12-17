"""Unified Stop lifecycle - on-screen Stop, Esc twice in 1s, launch shortcut."""
from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass
from typing import Callable, Optional

from ..native.backend import NativeError


def enabled() -> bool:
    return os.getenv("SKYDIVE_UNIFIED_STOP", "off") == "on"


@dataclass
class StopState:
    requested: bool = False
    requested_at: float = 0.0
    source: str = ""
    confirmed: bool = False


class StopManager:
    def __init__(self, session_id: str):
        self.session_id = session_id
        self.state = StopState()
        self._esc_presses: list[float] = []
        self._esc_window_s = 1.0
        self._callbacks: list[Callable[[], None]] = []

    def register_callback(self, callback: Callable[[], None]) -> None:
        self._callbacks.append(callback)

    def request_stop(self, source: str = "button") -> None:
        if not enabled():
            return
        self.state = StopState(
            requested=True,
            requested_at=time.monotonic(),
            source=source,
        )
        for cb in self._callbacks:
            try:
                cb()
            except Exception:
                pass

    def record_esc_press(self) -> bool:
        if not enabled():
            return False
        now = time.monotonic()
        self._esc_presses = [t for t in self._esc_presses if now - t < self._esc_window_s]
        self._esc_presses.append(now)
        if len(self._esc_presses) >= 2:
            self.request_stop("esc_twice")
            return True
        return False

    def is_stop_requested(self) -> bool:
        return self.state.requested

    def confirm_stop(self) -> None:
        self.state.confirmed = True

    def reset(self) -> None:
        self.state = StopState()
        self._esc_presses.clear()


# Registry
_managers: dict[str, StopManager] = {}


def get_stop_manager(session_id: str) -> StopManager:
    if session_id not in _managers:
        _managers[session_id] = StopManager(session_id)
    return _managers[session_id]


def remove_stop_manager(session_id: str) -> None:
    _managers.pop(session_id, None)


if __name__ == "__main__":
    import asyncio
    async def main():
        mgr = get_stop_manager("test")
        print(f"Stop requested: {mgr.is_stop_requested()}")
        mgr.record_esc_press()
        await asyncio.sleep(0.5)
        mgr.record_esc_press()
        print(f"Stop requested after Esc-Esc: {mgr.is_stop_requested()}")
    asyncio.run(main())


def _key_name(key) -> str:
    name = getattr(key, "name", None) or getattr(key, "char", None) or str(key)
    return str(name).replace("Key.", "").lower()


class DoubleEscListener:
    """Real key listener: two Esc presses within 1s call session stop.

    Uses pynput when available; ``listener_factory`` is injectable so tests
    drive a mocked listener. Registration actually starts the listener.
    """

    def __init__(self, stop_manager: StopManager, listener_factory=None,
                 clock=None):
        self.stop_manager = stop_manager
        self._factory = listener_factory
        self._clock = clock or time.monotonic
        self._listener = None
        self._presses: list[float] = []
        self.stop_calls = 0

    def on_press(self, key) -> None:
        if _key_name(key) != "esc":
            return
        now = self._clock()
        self._presses = [t for t in self._presses if now - t < 1.0]
        self._presses.append(now)
        if len(self._presses) >= 2:
            self._presses.clear()
            self.stop_calls += 1
            self.stop_manager.request_stop("esc_twice")

    def start(self):
        if self._factory is not None:
            self._listener = self._factory(on_press=self.on_press)
        else:
            from pynput import keyboard  # optional; macOS Input Monitoring
            self._listener = keyboard.Listener(on_press=self.on_press)
        self._listener.start()
        return self._listener

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
