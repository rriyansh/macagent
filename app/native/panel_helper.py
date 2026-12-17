"""Minimal macOS floating panel helper (S17): NSPanel, floating level.

JSON lines on stdin: {"cmd": "show"|"minimize"|"hide", "panel": {...}}
Stop/pause button presses are printed as JSON lines on stdout for the
session controller: {"action": "stop"} / {"action": "pause"}.
Top-center, draggable (movable by background), minimise does not stop the
task. Requires PyObjC/AppKit; unverified on real Mac, refuses elsewhere.
"""
from __future__ import annotations

import json
import sys

NS_FLOATING_WINDOW_LEVEL = 3


def main() -> int:
    if sys.platform != "darwin":
        print(json.dumps({"error": "skydive_requires_macos"}), file=sys.stderr)
        return 2
    try:
        from AppKit import (NSApplication, NSBackingStoreBuffered, NSPanel,
                            NSScreen, NSWindowStyleMaskClosable,
                            NSWindowStyleMaskTitled, NSWindowStyleMaskUtilityWindow)
        from Foundation import NSMakeRect
    except ImportError:
        print(json.dumps({"error": "skydive_requires_pyobjc"}), file=sys.stderr)
        return 2
    NSApplication.sharedApplication()
    screen = NSScreen.mainScreen().frame()
    width, height = 400.0, 100.0
    x = (screen.size.width - width) / 2  # top center
    y = screen.size.height - height - 24
    panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(x, y, width, height),
        NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
        | NSWindowStyleMaskUtilityWindow,
        NSBackingStoreBuffered, False)
    panel.setLevel_(NS_FLOATING_WINDOW_LEVEL)
    panel.setMovableByWindowBackground_(True)  # draggable
    panel.setHidesOnDeactivate_(False)
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        cmd = msg.get("cmd")
        if cmd == "show":
            panel.setTitle_(msg.get("panel", {}).get("title", "Skydive"))
            panel.makeKeyAndOrderFront_(None)
        elif cmd == "minimize":
            panel.miniaturize_(None)  # minimises; task keeps running
        elif cmd == "hide":
            panel.orderOut_(None)
        print(json.dumps({"ok": True, "cmd": cmd}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
