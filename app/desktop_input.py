"""Local, owner-confirmed mouse and keyboard input. No model or network hooks."""
from __future__ import annotations

from dataclasses import dataclass
import re
import shlex
import sys
import time


APP = {"finder": "com.apple.finder", "notes": "com.apple.Notes", "textedit": "com.apple.TextEdit"}
EDITORS = {"notes", "textedit"}
# Navigation only. Do not expose modifier chords, Escape/Return on dialogs, or global hotkeys.
KEY = {"tab": 48, "left": 123, "right": 124, "down": 125, "up": 126}
USAGE = (
    "position APP | move APP X Y | click APP X Y | key APP tab|left|right|up|down | "
    'type APP "plain text" | quit. APP: finder, notes, textedit. Keyboard: Notes/TextEdit only.'
)


class InputError(Exception):
    """An error message that contains no app data."""


@dataclass(frozen=True)
class Action:
    kind: str
    app: str
    x: int | None = None
    y: int | None = None
    key: str = ""
    text: str = ""

    def describe(self) -> str:
        detail = (
            f" ({self.x}, {self.y})" if self.kind in {"move", "click"}
            else f" {self.key}" if self.kind == "key"
            else f" {self.text!r}" if self.kind == "type" else ""
        )
        return f"{self.kind}{detail} in {self.app}"


class InputDeclined(InputError):
    """The owner declined an individual action."""


def parse(command: str) -> Action:
    if len(command) > 1024:
        raise InputError("Input command is too long.")
    try:
        words = shlex.split(command)
    except ValueError as exc:
        raise InputError("Use matching quotes for text.") from exc
    if len(words) < 2 or words[1] not in APP:
        raise InputError(USAGE)
    kind, app, *args = words
    if kind in {"move", "click"} and len(args) == 2:
        if not all(re.fullmatch(r"[0-9]{1,5}", val) for val in args):
            raise InputError("Use two non-negative whole-number display coordinates.")
        return Action(kind, app, int(args[0]), int(args[1]))
    if kind == "position" and not args:
        return Action(kind, app)
    if kind == "key" and app in EDITORS and len(args) == 1 and args[0] in KEY:
        return Action(kind, app, key=args[0])
    if kind == "type" and app in EDITORS and len(args) == 1:
        text = args[0]
        if not text.strip() or len(text) > 160 or not text.isprintable():
            raise InputError("Use 1–160 printable characters, without tabs or newlines.")
        return Action(kind, app, text=text)
    raise InputError(USAGE)


class MacInput:
    def __init__(self) -> None:
        try:
            import ApplicationServices as ax
            import AppKit as kit
            import Quartz as cg
        except ImportError as exc:
            raise InputError("Install the optional macOS input dependencies from the guide.") from exc
        self.ax, self.kit, self.cg = ax, kit, cg

    def check_permission(self) -> None:
        if not self.ax.AXIsProcessTrusted():
            raise InputError("Allow the local Python launcher in macOS Privacy & Security > Accessibility.")

    def attr(self, element, name):
        code, value = self.ax.AXUIElementCopyAttributeValue(element, name, None)
        return value if code == 0 else None

    def scope(self, name: str):
        current = self.kit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if current is None or current.bundleIdentifier() != APP[name]:
            raise InputError("The selected app is not frontmost. Nothing sent.")
        pid = int(current.processIdentifier())
        app = self.ax.AXUIElementCreateApplication(pid)
        window = self.attr(app, "AXFocusedWindow")
        focus = self.attr(app, "AXFocusedUIElement")
        if window is None or self.attr(window, "AXSubrole") != "AXStandardWindow":
            raise InputError("Focus a standard document or Finder window, not a sheet or dialog.")
        if focus is None:
            raise InputError("No focused element was reported.")
        self.check_node(focus)
        if not self.within(focus, window):
            raise InputError("The focused element was outside the selected window.")
        return pid, window, focus

    def check_node(self, element) -> str:
        role = self.attr(element, "AXRole")
        subrole = self.attr(element, "AXSubrole")
        if not role or "secure" in f"{role} {subrole}".lower() or role in {
            "AXSheet", "AXDialog", "AXPopover", "AXUnknown", "AXMenu", "AXMenuItem", "AXMenuBar", "AXMenuBarItem",
        } or subrole in {"AXDialog", "AXSystemDialog", "AXCloseButton", "AXMinimizeButton", "AXZoomButton"}:
            raise InputError("This control is inaccessible, protected, or outside the supported workspace.")
        return role

    def within(self, element, window) -> bool:
        for _ in range(25):
            if element is None:
                return False
            self.check_node(element)
            if element == window:
                return True
            element = self.attr(element, "AXParent")
        return False

    def target_at(self, pid: int, window, x: float, y: float) -> None:
        system = self.ax.AXUIElementCreateSystemWide()
        code, target = self.ax.AXUIElementCopyElementAtPosition(system, x, y, None)
        if code != 0 or target is None:
            raise InputError("No supported control at that position.")
        status, owner = self.ax.AXUIElementGetPid(target, None)
        if status != 0 or owner != pid or not self.within(target, window):
            raise InputError("That point is outside the focused target window.")

    def execute(self, action: Action) -> str:
        self.check_permission()
        pid, window, focus = self.scope(action.app)
        cg = self.cg
        if action.kind == "position":
            event = cg.CGEventCreate(None)
            if event is None:
                raise InputError("Could not read pointer position.")
            pt = cg.CGEventGetLocation(event)
            return f"Pointer: {round(pt.x)} {round(pt.y)} (Quartz screen coordinates)."

        flags = cg.CGEventSourceFlagsState(cg.kCGEventSourceStateCombinedSessionState)
        mask = cg.kCGEventFlagMaskCommand | cg.kCGEventFlagMaskControl | cg.kCGEventFlagMaskAlternate | cg.kCGEventFlagMaskShift
        if flags & mask:
            raise InputError("Release Command, Control, Option, and Shift before dispatch.")
        if action.kind in {"move", "click"}:
            x, y = action.x, action.y
            point = (x, y)
            if not cg.CGRectContainsPoint(cg.CGDisplayBounds(cg.CGMainDisplayID()), point):
                raise InputError("Only points on the main display are supported.")
            self.target_at(pid, window, x, y)
            if action.kind == "click":
                down = cg.CGEventCreateMouseEvent(None, cg.kCGEventLeftMouseDown, point, cg.kCGMouseButtonLeft)
                up = cg.CGEventCreateMouseEvent(None, cg.kCGEventLeftMouseUp, point, cg.kCGMouseButtonLeft)
                if down is None or up is None:
                    raise InputError("Could not prepare the click.")
            live_pid, live_window, _ = self.scope(action.app)
            if live_pid != pid or live_window != window:
                raise InputError("Target window changed. Nothing sent.")
            self.target_at(pid, window, x, y)
            if action.kind == "move":
                if cg.CGWarpMouseCursorPosition(point) != 0:
                    raise InputError("macOS did not move the pointer.")
                return "Pointer moved."
            cg.CGEventSetFlags(down, 0)
            cg.CGEventSetFlags(up, 0)
            cg.CGEventPostToPid(pid, down)
            cg.CGEventPostToPid(pid, up)
            return "Click sent. Check the target app for the result."

        if action.kind not in {"key", "type"} or action.app not in EDITORS:
            raise InputError("Unsupported input action.")
        if self.check_node(focus) != "AXTextArea":
            raise InputError("Click inside the document editor before sending keyboard input.")
        if action.kind == "key":
            down = cg.CGEventCreateKeyboardEvent(None, KEY[action.key], True)
            up = cg.CGEventCreateKeyboardEvent(None, KEY[action.key], False)
            if down is None or up is None:
                raise InputError("Could not prepare the navigation key.")
        live_pid, live_window, live_focus = self.scope(action.app)
        if (live_pid, live_window, live_focus) != (pid, window, focus):
            raise InputError("Keyboard focus changed. Nothing sent.")
        if action.kind == "type":
            # Set selected text via Accessibility rather than clipboard paste or injected shortcuts.
            if self.ax.AXUIElementSetAttributeValue(focus, "AXSelectedText", action.text) != 0:
                raise InputError("This editor did not accept text insertion.")
            return "Text inserted."
        cg.CGEventSetFlags(down, 0)
        cg.CGEventSetFlags(up, 0)
        cg.CGEventPostToPid(pid, down)
        cg.CGEventPostToPid(pid, up)
        return "Navigation key sent. Check the editor for the result."


def interactive(command: str, *, backend=None, wait=time.sleep) -> str:
    if backend is None and (sys.platform != "darwin" or not sys.stdin.isatty()):
        raise InputError("Run this interactively from Terminal on your Mac.")
    action = parse(command)
    return review_action(action, backend=backend, wait=wait)


def review_action(action: Action, *, backend=None, wait=time.sleep, raise_on_decline=False) -> str:
    if backend is None and (sys.platform != "darwin" or not sys.stdin.isatty()):
        raise InputError("Run this interactively from Terminal on your Mac.")
    backend = backend if backend is not None else MacInput()
    backend.check_permission()
    print("Review:", action.describe(), flush=True)
    if input("Type GO to approve this one action: ").strip() != "GO":
        if raise_on_decline:
            raise InputDeclined("Cancelled. Nothing sent.")
        return "Cancelled. Nothing sent."
    print(f"Switch to {action.app} now. Dispatch in 4 seconds. Ctrl+C in Terminal cancels.", flush=True)
    try:
        wait(4)
        return backend.execute(action)
    except InputError:
        raise
    except Exception as exc:
        raise InputError("macOS could not complete the action. Inspect the app before retrying.") from exc


def main() -> int:
    if sys.platform != "darwin" or not sys.stdin.isatty():
        print("Run this interactively from Terminal on your Mac.", file=sys.stderr)
        return 1
    print(USAGE)
    while True:
        try:
            line = input("Mac input > ").strip()
            if line == "quit":
                return 0
            if line:
                print(interactive(line))
        except (KeyboardInterrupt, EOFError):
            return 0
        except InputError as exc:
            print(str(exc), file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
