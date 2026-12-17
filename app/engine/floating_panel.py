"""Floating panel - top-center, draggable, minimizable, browser mirror."""
from __future__ import annotations

import json
import os
import subprocess
import sys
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



NS_FLOATING_WINDOW_LEVEL = 3


class PanelController:
    """Forwards panel state to the native NSPanel helper subprocess and
    routes stop/pause actions back to the session controller callbacks."""

    def __init__(self, manager: "PanelManager", sender=None,
                 on_stop=None, on_pause=None):
        self.manager = manager
        self._sender = sender or self._subprocess_send
        self.on_stop = on_stop
        self.on_pause = on_pause
        self._proc = None

    def _subprocess_send(self, msg: dict) -> None:
        if self._proc is None or self._proc.poll() is not None:
            self._proc = subprocess.Popen(
                [sys.executable, "-m", "app.native.panel_helper"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self._proc.stdin.write(json.dumps(msg) + "\n")
        self._proc.stdin.flush()

    def _panel_msg(self, cmd: str) -> dict:
        panel = self.manager.get_panel()
        data = panel.to_dict() if panel else {}
        data.update({"position": PanelPosition.TOP_CENTER.value,
                     "level": NS_FLOATING_WINDOW_LEVEL,
                     "draggable": True, "minimizable": True,
                     "actions": ["stop", "pause"]})
        return {"cmd": cmd, "panel": data}

    def show(self) -> None:
        self._sender(self._panel_msg("show"))

    def minimize(self) -> None:
        # Minimise without stopping: state only, no stop callback.
        self.manager.update_state(PanelState.MINIMIZED)
        self._sender(self._panel_msg("minimize"))

    def handle_action(self, action: str) -> None:
        if action == "stop" and self.on_stop:
            self.on_stop()
        elif action == "pause" and self.on_pause:
            self.on_pause()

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
