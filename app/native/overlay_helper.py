"""Minimal macOS overlay helper (S5-S7): transparent NSWindow over target.

Reads one JSON command per line on stdin:
  {"cmd": "draw", "shape": {...}, "style": {...}, "target_window": 123}
  {"cmd": "clear"}
  {"cmd": "remove", "shape_id": "..."}
The pinned upstream client exposes no callable overlay API, so this helper
is invoked through the same native-client subprocess contract (JSON on
stdin, no shell). Requires PyObjC/AppKit on macOS; unverified on real Mac
and refuses to run elsewhere.
"""
from __future__ import annotations

import json
import sys


def main() -> int:
    if sys.platform != "darwin":
        print(json.dumps({"error": "skydive_requires_macos"}), file=sys.stderr)
        return 2
    try:
        from AppKit import (NSApplication, NSBackingStoreBuffered, NSColor,
                            NSWindow, NSWindowStyleMaskBorderless)
        from Foundation import NSMakeRect
    except ImportError:
        print(json.dumps({"error": "skydive_requires_pyobjc"}), file=sys.stderr)
        return 2
    app = NSApplication.sharedApplication()
    window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(0, 0, 1920, 1080), NSWindowStyleMaskBorderless,
        NSBackingStoreBuffered, False)
    window.setOpaque_(False)
    window.setBackgroundColor_(NSColor.clearColor())
    window.setIgnoresMouseEvents_(True)
    window.setLevel_(25)  # above normal windows, below screen saver
    shapes: dict[str, dict] = {}
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        cmd = msg.get("cmd")
        if cmd == "draw":
            shape = msg["shape"]
            shapes[shape["id"]] = shape
            target = msg.get("target_window")
            if target:
                window.orderWindow_relativeTo_(1, int(target))  # above target
            window.makeKeyAndOrderFront_(None)
            # Drawing is done by the content view's drawRect_ in the full
            # client; shape/style/target are retained here for redraw.
            window.contentView().setNeedsDisplay_(True)
        elif cmd == "remove":
            shapes.pop(msg.get("shape_id"), None)
            window.contentView().setNeedsDisplay_(True)
        elif cmd == "clear":
            shapes.clear()
            window.orderOut_(None)
        print(json.dumps({"ok": True, "shapes": len(shapes)}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
