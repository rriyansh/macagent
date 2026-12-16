"""Minimise does not stop - X on panel doesn't end task."""
from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum

from ..native.backend import NativeError


def enabled() -> bool:
    return os.getenv("SKYDIVE_MINIMIZE_NOT_STOP", "off") == "on"


class PanelVisibility(str, Enum):
    VISIBLE = "visible"
    MINIMIZED = "minimized"
    HIDDEN = "hidden"


@dataclass
class PanelState:
    visibility: PanelVisibility = PanelVisibility.VISIBLE
    task_running: bool = False


class PanelVisibilityManager:
    def __init__(self, session_id: str):
        self.session_id = session_id
        self.state = PanelState()

    def set_visibility(self, visibility: PanelVisibility) -> None:
        if not enabled():
            return
        self.state.visibility = visibility
        # Task continues running even when minimized

    def set_task_running(self, running: bool) -> None:
        self.state.task_running = running

    def is_task_running(self) -> bool:
        return self.state.task_running

    def is_visible(self) -> bool:
        return self.state.visibility == PanelVisibility.VISIBLE

    def is_minimized(self) -> bool:
        return self.state.visibility == PanelVisibility.MINIMIZED


# Registry
_managers: dict[str, PanelVisibilityManager] = {}


def get_visibility_manager(session_id: str) -> PanelVisibilityManager:
    if session_id not in _managers:
        _managers[session_id] = PanelVisibilityManager(session_id)
    return _managers[session_id]


def remove_visibility_manager(session_id: str) -> None:
    _managers.pop(session_id, None)


if __name__ == "__main__":
    mgr = get_visibility_manager("test")
    mgr.set_task_running(True)
    print(f"Task running: {mgr.is_task_running()}")
    mgr.set_visibility(PanelVisibility.MINIMIZED)
    print(f"Minimized: {mgr.is_minimized()}, Task still running: {mgr.is_task_running()}")
