"""Overlay drawing - circles, arrows, rectangles, freehand, text, flowchart shapes."""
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
    return os.getenv("SKYDIVE_OVERLAY", "off") == "on"


class ShapeType(str, Enum):
    CIRCLE = "circle"
    ARROW = "arrow"
    RECTANGLE = "rectangle"
    FREEHAND = "freehand"
    TEXT = "text"
    FLOWCHART_RECT = "flowchart_rect"
    FLOWCHART_DIAMOND = "flowchart_diamond"
    FLOWCHART_ELLIPSE = "flowchart_ellipse"


@dataclass
class Shape:
    id: str
    type: ShapeType
    x: float
    y: float
    width: float
    height: float
    color: str = "#FF0000"
    bg_color: str = "transparent"
    stroke_width: float = 2.0
    text: str = ""
    font_size: float = 14.0
    points: list[tuple[float, float]] = field(default_factory=list)  # For freehand


@dataclass
class OverlayStyle:
    color: str = "#FF0000"
    bg_color: str = "transparent"
    stroke_width: float = 2.0
    font_size: float = 14.0



def shape_to_dict(shape: Shape) -> dict:
    return {"id": shape.id, "type": shape.type.value, "x": shape.x, "y": shape.y,
            "width": shape.width, "height": shape.height, "color": shape.color,
            "bg_color": shape.bg_color, "stroke_width": shape.stroke_width,
            "text": shape.text, "font_size": shape.font_size,
            "points": [list(pt) for pt in shape.points]}


def style_to_dict(style: OverlayStyle) -> dict:
    return {"color": style.color, "bg_color": style.bg_color,
            "stroke_width": style.stroke_width, "font_size": style.font_size}


class OverlayRenderer:
    """Forwards draw/clear to the native overlay helper subprocess.

    ``sender`` is injectable for mocked tests; by default each command is
    one JSON line to ``python -m app.native.overlay_helper`` (the native
    client subprocess contract). The pinned upstream exposes no callable
    overlay API, hence the local NSWindow helper.
    """

    def __init__(self, sender=None, target_window: int | None = None):
        self._sender = sender or self._subprocess_send
        self.target_window = target_window
        self._proc = None

    def _subprocess_send(self, msg: dict) -> None:
        if self._proc is None or self._proc.poll() is not None:
            self._proc = subprocess.Popen(
                [sys.executable, "-m", "app.native.overlay_helper"],
                stdin=subprocess.PIPE, text=True)
        self._proc.stdin.write(json.dumps(msg) + "\n")
        self._proc.stdin.flush()

    def draw(self, shape: Shape, style: OverlayStyle,
             target_window: int | None = None) -> None:
        self._sender({"cmd": "draw", "shape": shape_to_dict(shape),
                      "style": style_to_dict(style),
                      "target_window": target_window or self.target_window})

    def remove(self, shape_id: str) -> None:
        self._sender({"cmd": "remove", "shape_id": shape_id})

    def clear(self) -> None:
        self._sender({"cmd": "clear"})

class OverlayManager:
    def __init__(self, session_id: str, renderer: OverlayRenderer | None = None,
                 target_window: int | None = None):
        self.session_id = session_id
        self.shapes: dict[str, Shape] = {}
        self.style = OverlayStyle()
        self.renderer = renderer
        self.target_window = target_window

    def add_shape(self, shape: Shape) -> Shape:
        self.shapes[shape.id] = shape
        if enabled():
            renderer = self.renderer or OverlayRenderer(target_window=self.target_window)
            renderer.draw(shape, self.style, self.target_window)
        return shape

    def remove_shape(self, shape_id: str) -> bool:
        if shape_id in self.shapes:
            del self.shapes[shape_id]
            if enabled() and self.renderer:
                self.renderer.remove(shape_id)
            return True
        return False

    def clear_all(self) -> int:
        count = len(self.shapes)
        self.shapes.clear()
        if enabled():
            renderer = self.renderer or OverlayRenderer(target_window=self.target_window)
            renderer.clear()
        return count

    def get_shapes(self) -> list[Shape]:
        return list(self.shapes.values())

    def set_style(self, style: OverlayStyle) -> None:
        self.style = style

    def get_style(self) -> OverlayStyle:
        return self.style


# Helper functions for creating shapes
def create_circle(x: float, y: float, radius: float, color: str = "#FF0000",
                  stroke_width: float = 2.0) -> Shape:
    return Shape(
        id=uuid4().hex[:8],
        type=ShapeType.CIRCLE,
        x=x - radius, y=y - radius,
        width=radius * 2, height=radius * 2,
        color=color, stroke_width=stroke_width,
    )


def create_arrow(x1: float, y1: float, x2: float, y2: float,
                 color: str = "#FF0000", stroke_width: float = 2.0) -> Shape:
    return Shape(
        id=uuid4().hex[:8],
        type=ShapeType.ARROW,
        x=x1, y=y1,
        width=x2 - x1, height=y2 - y1,
        color=color, stroke_width=stroke_width,
    )


def create_rectangle(x: float, y: float, width: float, height: float,
                     color: str = "#FF0000", bg_color: str = "transparent",
                     stroke_width: float = 2.0) -> Shape:
    return Shape(
        id=uuid4().hex[:8],
        type=ShapeType.RECTANGLE,
        x=x, y=y, width=width, height=height,
        color=color, bg_color=bg_color, stroke_width=stroke_width,
    )


def create_freehand(points: list[tuple[float, float]],
                    color: str = "#FF0000", stroke_width: float = 2.0) -> Shape:
    if not points:
        raise ValueError("Freehand requires at least one point")
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return Shape(
        id=uuid4().hex[:8],
        type=ShapeType.FREEHAND,
        x=min(xs), y=min(ys),
        width=max(xs) - min(xs), height=max(ys) - min(ys),
        color=color, stroke_width=stroke_width,
        points=points,
    )


def create_text(x: float, y: float, text: str,
                color: str = "#FF0000", bg_color: str = "transparent",
                font_size: float = 14.0) -> Shape:
    return Shape(
        id=uuid4().hex[:8],
        type=ShapeType.TEXT,
        x=x, y=y,
        width=len(text) * font_size * 0.6, height=font_size * 1.5,
        color=color, bg_color=bg_color, text=text, font_size=font_size,
    )


def create_flowchart_rect(x: float, y: float, width: float, height: float,
                          text: str = "", color: str = "#FF0000",
                          bg_color: str = "transparent", stroke_width: float = 2.0,
                          font_size: float = 14.0) -> Shape:
    return Shape(
        id=uuid4().hex[:8],
        type=ShapeType.FLOWCHART_RECT,
        x=x, y=y, width=width, height=height,
        color=color, bg_color=bg_color, stroke_width=stroke_width,
        text=text, font_size=font_size,
    )


def create_flowchart_diamond(x: float, y: float, size: float,
                             text: str = "", color: str = "#FF0000",
                             bg_color: str = "transparent", stroke_width: float = 2.0,
                             font_size: float = 14.0) -> Shape:
    return Shape(
        id=uuid4().hex[:8],
        type=ShapeType.FLOWCHART_DIAMOND,
        x=x, y=y, width=size, height=size,
        color=color, bg_color=bg_color, stroke_width=stroke_width,
        text=text, font_size=font_size,
    )


def create_flowchart_ellipse(x: float, y: float, width: float, height: float,
                             text: str = "", color: str = "#FF0000",
                             bg_color: str = "transparent", stroke_width: float = 2.0,
                             font_size: float = 14.0) -> Shape:
    return Shape(
        id=uuid4().hex[:8],
        type=ShapeType.FLOWCHART_ELLIPSE,
        x=x, y=y, width=width, height=height,
        color=color, bg_color=bg_color, stroke_width=stroke_width,
        text=text, font_size=font_size,
    )


# Registry for session overlays
_overlays: dict[str, OverlayManager] = {}


def get_overlay(session_id: str) -> OverlayManager:
    if session_id not in _overlays:
        _overlays[session_id] = OverlayManager(session_id)
    return _overlays[session_id]


def remove_overlay(session_id: str) -> None:
    _overlays.pop(session_id, None)


if __name__ == "__main__":
    overlay = get_overlay("test")
    circle = create_circle(100, 100, 50)
    overlay.add_shape(circle)
    print(f"Added circle: {circle}")
    arrow = create_arrow(0, 0, 200, 200)
    overlay.add_shape(arrow)
    print(f"Added arrow: {arrow}")
    print(f"Total shapes: {len(overlay.get_shapes())}")
