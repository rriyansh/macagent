"""Floating panel - top-center, draggable, minimizable, browser mirror."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional
from uuid import uuid4

from ..native.backend import NativeError


def enabled() -> bool:
    return os.getenv("SKYDIVE_FLOATING_PANEL", "off") == "on"


class PanelPosition(str, Enum):
    TOP_CENTER = "top_center"
    TOP_LEFT = "top_left"
    TOP_RIGHT = "top_right"
    BOTTOM_LEFT = "bottom_left"
    BOTTOM_RIGHT = "bottom_right"


class PanelState(str, Enum):
    EXPANDED = "expanded"
    MINIMIZED = "minimized"
    HIDDEN = "hidden"


@dataclass
class FloatingPanel:
    id: str
    session_id: str
    position: PanelPosition = PanelPosition.TOP_CENTER
    state: PanelState = PanelState.EXPANDED
    x: float = 0.0
    y: float = 0.0
    width: float = 400.0
    height: float = 100.0
    title: str = "Skydive"
    content: dict = field(default_factory=dict)
    draggable: bool = True
    minimizable: bool = True

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "session_id": self.session_id,
            "position": self.position.value,
            "state": self.state.value,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "title": self.title,
            "content": self.content,
            "draggable": self.draggable,
            "minimizable": self.minimizable,
        }


class PanelManager:
    def __init__(self, session_id: str):
        self.session_id = session_id
        self.panel: Optional[FloatingPanel] = None

    def create_panel(self, title: str = "Skydive") -> FloatingPanel:
        if not enabled():
            raise NativeError("skydive_floating_panel_disabled")
        self.panel = FloatingPanel(
            id=uuid4().hex[:8],
            session_id=self.session_id,
            title=title,
        )
        return self.panel

    def get_panel(self) -> Optional[FloatingPanel]:
        return self.panel

    def update_position(self, x: float, y: float) -> Optional[FloatingPanel]:
        if self.panel:
            self.panel.x = x
            self.panel.y = y
        return self.panel

    def update_state(self, state: PanelState) -> Optional[FloatingPanel]:
        if self.panel:
            self.panel.state = state
        return self.panel

    def update_content(self, content: dict) -> Optional[FloatingPanel]:
        if self.panel:
            self.panel.content = content
        return self.panel

    def destroy(self) -> None:
        self.panel = None


# Registry for session panels
_panels: dict[str, PanelManager] = {}


def get_panel_manager(session_id: str) -> PanelManager:
    if session_id not in _panels:
        _panels[session_id] = PanelManager(session_id)
    return _panels[session_id]


def remove_panel_manager(session_id: str) -> None:
    _panels.pop(session_id, None)


if __name__ == "__main__":
    manager = get_panel_manager("test")
    panel = manager.create_panel("Test Panel")
    print(f"Created panel: {panel.to_dict()}")
    panel.state = PanelState.MINIMIZED
    print(f"Minimized: {panel.to_dict()}")
