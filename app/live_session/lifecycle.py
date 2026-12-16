"""Offline lifecycle primitives. No platform hooks or provider billing assumptions."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic
from typing import Literal, Protocol

Shortcut = str
DEFAULT_SHORTCUT = "Ctrl+Space"
ALLOWED_SHORTCUTS = frozenset({
    DEFAULT_SHORTCUT, "Ctrl+Shift+Space", "Ctrl+Alt+Space",
    "Cmd+Shift+Space", "Alt+Shift+Space",
})
NOTICE_PERCENTAGES = tuple(range(10, 100, 10))


class KeyListener(Protocol):
    def subscribe(self, callback: Callable[[Shortcut], None]) -> Callable[[], None]:
        """Deliver normalized key-down edges, not auto-repeat; return unsubscribe."""


@dataclass(frozen=True)
class LifecycleView:
    state: Literal["ready", "active", "active_minimized", "stopped"]
    indicator_visible: bool
    activation_requested: bool


class Lifecycle:
    """One subscribed session. Activation opens consent UI; it does not start work."""

    def __init__(
        self, *, listener: KeyListener, on_stop: Callable[[], None],
        activate_shortcut: Shortcut = DEFAULT_SHORTCUT,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if activate_shortcut not in ALLOWED_SHORTCUTS:
            raise ValueError("unsupported activation shortcut")
        self._clock = clock
        self._life: Literal["ready", "active", "active_minimized", "stopped"] = "ready"
        self._activation_requested = False
        self._last_escape: float | None = None
        self._on_stop = on_stop
        self._shortcut = activate_shortcut
        self._unsubscribe = listener.subscribe(self.key_down)

    @property
    def view(self) -> LifecycleView:
        return LifecycleView(
            self._life, self._life in ("active", "active_minimized"),
            self._activation_requested,
        )

    def start(self) -> None:
        """Called by host only after obtaining the session's explicit consent."""
        if self._life != "ready":
            raise RuntimeError("session is not ready")
        self._activation_requested = False
        self._last_escape = None
        self._life = "active"

    def set_minimized(self, minimized: bool) -> None:
        if self._life in ("active", "active_minimized"):
            self._life = "active_minimized" if minimized else "active"

    def key_down(self, key: Shortcut) -> None:
        if self._life == "ready" and key == self._shortcut:
            self._activation_requested = True
            return
        if self._life not in ("active", "active_minimized"):
            return
        if key != "Escape":
            return
        now = self._clock()
        if self._last_escape is not None and 0 <= now - self._last_escape <= 1:
            self.stop()
        else:
            self._last_escape = now

    def stop(self) -> None:
        """Stop button and double-Escape use the same irreversible transition."""
        if self._life == "stopped":
            return
        self._life = "stopped"
        self._activation_requested = False
        self._last_escape = None
        try:
            self._on_stop()
        finally:
            self._unsubscribe()


@dataclass(frozen=True)
class UsageView:
    local_requests: int
    reference_requests: int
    paused: bool
    notices: tuple[int, ...]


class LocalUsage:
    """Counts locally attempted requests; not provider quota, cost, or billing."""

    def __init__(self, reference_requests: int, *, pause_percent: int | None = 100):
        if type(reference_requests) is not int or reference_requests <= 0:
            raise ValueError("reference_requests must be a positive integer")
        if pause_percent is not None and (
            type(pause_percent) is not int or not 1 <= pause_percent <= 100
        ):
            raise ValueError("pause_percent must be 1–100 or None")
        self._reference = reference_requests
        self._pause_percent = pause_percent
        self._local_requests = 0

    def _reached(self, percent: int) -> bool:
        return self._local_requests * 100 >= percent * self._reference

    def _view(self, notices: tuple[int, ...] = ()) -> UsageView:
        paused = self._pause_percent is not None and self._reached(self._pause_percent)
        return UsageView(self._local_requests, self._reference, paused, notices)

    @property
    def view(self) -> UsageView:
        return self._view()

    def reserve_request(self) -> UsageView:
        """Reserve before dispatch; the request crossing the pause point is allowed."""
        if self.view.paused:
            raise RuntimeError("local request budget paused")
        previous = self._local_requests
        self._local_requests += 1
        return self._view(tuple(
            p for p in NOTICE_PERCENTAGES
            if previous * 100 < p * self._reference and self._reached(p)
        ))

    def extend_reference(self, reference_requests: int) -> UsageView:
        """Explicitly raise a local budget while retaining the request count."""
        if type(reference_requests) is not int or reference_requests <= self._reference:
            raise ValueError("new reference must exceed current reference")
        self._reference = reference_requests
        return self.view
