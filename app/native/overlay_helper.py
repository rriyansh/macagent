"""macOS overlay helper (S5-S7): transparent non-activating NSPanel that
actually paints shapes in drawRect_ via AppKit/Core Graphics.

Reads one JSON command per line on stdin (unchanged forwarding contract):
  {"cmd": "draw", "shape": {...}, "style": {...}, "target_window": 123}
  {"cmd": "clear"}  {"cmd": "remove", "shape_id": "..."}

Shape coordinates use the adapter's top-left origin; painting flips Y
into AppKit's bottom-left space using the view height so the overlay
lands on the target window, not mirrored on the desktop.

The drawing plan (``paint_shapes``) is pure and context-injected so a
mocked context on Linux can assert the exact primitives/colours; the
real ``AppKitContext`` executes the same calls with NSBezierPath/NSColor
inside ``drawRect_``. Requires PyObjC/AppKit on macOS; unverified on
real Mac and refuses to run elsewhere.
"""
from __future__ import annotations

import json
import math
import sys

# NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel.
# Non-activating: showing the overlay must never steal focus/key status
# from the target app.
STYLE_MASK_BORDERLESS = 0
STYLE_MASK_NONACTIVATING_PANEL = 1 << 7
PANEL_STYLE_MASK = STYLE_MASK_BORDERLESS | STYLE_MASK_NONACTIVATING_PANEL
PANEL_LEVEL = 25  # above normal windows, below screen saver


def parse_color(value: str, alpha: float = 1.0) -> tuple[float, float, float, float]:
    """'#RRGGBB' -> (r, g, b, a) floats; 'transparent' -> alpha 0."""
    if not value or value == "transparent":
        return (0.0, 0.0, 0.0, 0.0)
    text = value.lstrip("#")
    if len(text) != 6:
        return (1.0, 0.0, 0.0, alpha)
    try:
        r, g, b = (int(text[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except ValueError:
        return (1.0, 0.0, 0.0, alpha)
    return (r, g, b, alpha)


def _flip(shape: dict, view_height: float) -> tuple[float, float, float, float]:
    x, y = float(shape["x"]), float(shape["y"])
    w, h = float(shape["width"]), float(shape["height"])
    return x, view_height - y - h, w, h


def _label(ctx, shape: dict, rect: tuple[float, float, float, float]) -> None:
    text = shape.get("text") or ""
    if text:
        ctx.text(text, rect, font_size=float(shape.get("font_size", 14.0)),
                 color=parse_color(shape.get("color", "#FF0000")))


def paint_shape(ctx, shape: dict, view_height: float) -> None:
    """Paint one stored shape dict onto a drawing context.

    Context protocol (mocked in tests, AppKitContext on macOS):
    set_stroke_color(rgba), set_fill_color(rgba), set_line_width(px),
    ellipse(rect), rect(rect), rounded_rect(rect, radius),
    polygon(points), line(p1, p2), path(points), text(s, rect, ...).
    """
    kind = shape["type"]
    stroke = parse_color(shape.get("color", "#FF0000"))
    bg = shape.get("bg_color", "transparent")
    fill = parse_color(bg, 0.25) if bg != "transparent" else (
        stroke[0], stroke[1], stroke[2], 0.25)
    ctx.set_stroke_color(stroke)
    ctx.set_fill_color(fill)
    ctx.set_line_width(float(shape.get("stroke_width", 2.0)))
    rect = _flip(shape, view_height)

    if kind in ("circle", "flowchart_ellipse"):
        ctx.ellipse(rect)
        _label(ctx, shape, rect)
    elif kind == "rectangle":
        ctx.rect(rect)
        _label(ctx, shape, rect)
    elif kind == "flowchart_rect":
        ctx.rounded_rect(rect, radius=8.0)
        _label(ctx, shape, rect)
    elif kind == "flowchart_diamond":
        x, y, w, h = rect
        ctx.polygon([(x + w / 2, y + h), (x + w, y + h / 2),
                     (x + w / 2, y), (x, y + h / 2)])
        _label(ctx, shape, rect)
    elif kind == "arrow":
        x1, y1 = float(shape["x"]), view_height - float(shape["y"])
        x2 = float(shape["x"]) + float(shape["width"])
        y2 = view_height - (float(shape["y"]) + float(shape["height"]))
        ctx.line((x1, y1), (x2, y2))
        angle = math.atan2(y2 - y1, x2 - x1)
        head = 12.0
        ctx.polygon([
            (x2, y2),
            (x2 - head * math.cos(angle - math.pi / 6),
             y2 - head * math.sin(angle - math.pi / 6)),
            (x2 - head * math.cos(angle + math.pi / 6),
             y2 - head * math.sin(angle + math.pi / 6)),
        ])
    elif kind == "freehand":
        points = [(float(px), view_height - float(py))
                  for px, py in shape.get("points", [])]
        if points:
            ctx.path(points)
    elif kind == "text":
        _label(ctx, shape, rect)
    else:
        ctx.rect(rect)


def paint_shapes(ctx, shapes: dict, view_height: float) -> None:
    for shape in shapes.values():
        paint_shape(ctx, shape, view_height)


class OverlayState:
    """Stored shapes + redraw signalling (clear -> setNeedsDisplay)."""

    def __init__(self, view=None):
        self.shapes: dict[str, dict] = {}
        self.view = view

    def _redraw(self) -> None:
        if self.view is not None:
            self.view.setNeedsDisplay_(True)

    def draw(self, shape: dict) -> None:
        self.shapes[shape["id"]] = shape
        self._redraw()

    def remove(self, shape_id: str | None) -> None:
        self.shapes.pop(shape_id, None)
        self._redraw()

    def clear(self) -> None:
        self.shapes.clear()
        self._redraw()


def _make_appkit_context():
    """Real Core Graphics/AppKit drawing context (macOS only)."""
    from AppKit import (NSBezierPath, NSColor, NSFont,
                        NSForegroundColorAttributeName, NSFontAttributeName)
    from Foundation import NSMakePoint, NSMakeRect, NSString

    class AppKitContext:
        def __init__(self):
            self._stroke = NSColor.redColor()
            self._fill = NSColor.clearColor()
            self._width = 2.0

        def set_stroke_color(self, rgba):
            self._stroke = NSColor.colorWithCalibratedRed_green_blue_alpha_(*rgba)

        def set_fill_color(self, rgba):
            self._fill = NSColor.colorWithCalibratedRed_green_blue_alpha_(*rgba)

        def set_line_width(self, width):
            self._width = width

        def _paint(self, path):
            self._fill.setFill()
            path.fill()
            self._stroke.setStroke()
            path.setLineWidth_(self._width)
            path.stroke()

        def ellipse(self, rect):
            self._paint(NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(*rect)))

        def rect(self, rect):
            self._paint(NSBezierPath.bezierPathWithRect_(NSMakeRect(*rect)))

        def rounded_rect(self, rect, radius=8.0):
            self._paint(NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                NSMakeRect(*rect), radius, radius))

        def polygon(self, points):
            path = NSBezierPath.bezierPath()
            path.moveToPoint_(NSMakePoint(*points[0]))
            for point in points[1:]:
                path.lineToPoint_(NSMakePoint(*point))
            path.closePath()
            self._paint(path)

        def line(self, p1, p2):
            path = NSBezierPath.bezierPath()
            path.moveToPoint_(NSMakePoint(*p1))
            path.lineToPoint_(NSMakePoint(*p2))
            self._stroke.setStroke()
            path.setLineWidth_(self._width)
            path.stroke()

        def path(self, points):
            path = NSBezierPath.bezierPath()
            path.moveToPoint_(NSMakePoint(*points[0]))
            for point in points[1:]:
                path.lineToPoint_(NSMakePoint(*point))
            self._stroke.setStroke()
            path.setLineWidth_(self._width)
            path.stroke()

        def text(self, value, rect, font_size=14.0, color=(1.0, 0.0, 0.0, 1.0)):
            attrs = {
                NSFontAttributeName: NSFont.systemFontOfSize_(font_size),
                NSForegroundColorAttributeName:
                    NSColor.colorWithCalibratedRed_green_blue_alpha_(*color),
            }
            NSString.stringWithString_(value).drawInRect_withAttributes_(
                NSMakeRect(*rect), attrs)

    return AppKitContext()


def main() -> int:
    if sys.platform != "darwin":
        print(json.dumps({"error": "skydive_requires_macos"}), file=sys.stderr)
        return 2
    try:
        from AppKit import (NSApplication, NSBackingStoreBuffered, NSColor,
                            NSPanel, NSView)
        from Foundation import NSMakeRect
    except ImportError:
        print(json.dumps({"error": "skydive_requires_pyobjc"}), file=sys.stderr)
        return 2

    state = OverlayState()

    class OverlayView(NSView):
        def drawRect_(self, _rect):
            paint_shapes(_make_appkit_context(), state.shapes,
                         self.bounds().size.height)

        def isFlipped(self):
            return False  # paint_shape flips Y explicitly

    app = NSApplication.sharedApplication()
    _ = app
    window = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(0, 0, 1920, 1080), PANEL_STYLE_MASK,
        NSBackingStoreBuffered, False)
    window.setOpaque_(False)
    window.setBackgroundColor_(NSColor.clearColor())
    window.setIgnoresMouseEvents_(True)
    window.setLevel_(PANEL_LEVEL)
    window.setBecomesKeyOnlyIfNeeded_(True)
    view = OverlayView.alloc().initWithFrame_(NSMakeRect(0, 0, 1920, 1080))
    window.setContentView_(view)
    state.view = view
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        cmd = msg.get("cmd")
        if cmd == "draw":
            state.draw(msg["shape"])
            target = msg.get("target_window")
            if target:
                window.orderWindow_relativeTo_(1, int(target))
            window.orderFrontRegardless()  # never makeKey: no focus steal
        elif cmd == "remove":
            state.remove(msg.get("shape_id"))
        elif cmd == "clear":
            state.clear()
            window.orderOut_(None)
        print(json.dumps({"ok": True, "shapes": len(state.shapes)}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
