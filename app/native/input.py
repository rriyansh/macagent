"""Broad mouse and keyboard actions for Skydive input control."""
from __future__ import annotations

import asyncio
import os
import re
import subprocess
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from ..native.backend import NativeError
from ..native import get_backend
from ..tools.base import Tool, prop


def enabled() -> bool:
    return os.getenv("SKYDIVE_INPUT", "off") == "on"


_BUNDLE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*(\.[A-Za-z0-9][A-Za-z0-9-]*)+")
_KEY_NAME = re.compile(r"[A-Za-z0-9 ]{1,32}")


def _validate_bundle_id(bundle_id: str) -> str:
    """Reject anything that is not a plain bundle identifier.

    Bundle IDs are interpolated into AppleScript; validating the shape
    keeps a crafted value from breaking out of the quoted string.
    """
    if not _BUNDLE_ID.fullmatch(bundle_id):
        raise NativeError("skydive_input_denied", "Invalid bundle identifier")
    return bundle_id


def _escape_applescript_text(text: str) -> str:
    """Escape text for an AppleScript double-quoted string literal."""
    if any(ord(char) < 0x20 and char not in "\t" for char in text):
        raise NativeError("skydive_input_denied", "Control characters cannot be typed")
    return text.replace("\\", "\\\\").replace('"', '\\"')


class MouseButton(str, Enum):
    LEFT = "left"
    RIGHT = "right"
    MIDDLE = "middle"


class KeyAction(str, Enum):
    PRESS = "press"
    RELEASE = "release"
    COMBO = "combo"


@dataclass(frozen=True)
class InputResult:
    ok: bool
    action: str
    details: str | None = None


class InputBackend(Protocol):
    async def mouse_move(self, x: int, y: int, duration_ms: int = 500) -> InputResult: ...
    async def mouse_click(self, x: int, y: int, button: MouseButton = MouseButton.LEFT, count: int = 1) -> InputResult: ...
    async def mouse_drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 500) -> InputResult: ...
    async def mouse_scroll(self, x: int, y: int, dx: int, dy: int) -> InputResult: ...
    async def key_type(self, text: str, delay_ms: int = 50) -> InputResult: ...
    async def key_press(self, key: str, action: KeyAction = KeyAction.PRESS) -> InputResult: ...
    async def key_combo(self, keys: str) -> InputResult: ...
    async def wait(self, duration_ms: int) -> InputResult: ...
    async def open_app(self, bundle_id: str) -> InputResult: ...
    async def focus_window(self, bundle: str, pid: int, window_id: int) -> InputResult: ...


class MockInputBackend:
    def __init__(self):
        self.calls = []

    async def mouse_move(self, x: int, y: int, duration_ms: int = 500) -> InputResult:
        self.calls.append(("mouse_move", x, y, duration_ms))
        return InputResult(True, "mouse_move", f"moved to ({x}, {y}) in {duration_ms}ms")

    async def mouse_click(self, x: int, y: int, button: MouseButton = MouseButton.LEFT, count: int = 1) -> InputResult:
        self.calls.append(("mouse_click", x, y, button.value, count))
        return InputResult(True, "mouse_click", f"{button.value} click at ({x}, {y}) x{count}")

    async def mouse_drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 500) -> InputResult:
        self.calls.append(("mouse_drag", x1, y1, x2, y2, duration_ms))
        return InputResult(True, "mouse_drag", f"dragged from ({x1}, {y1}) to ({x2}, {y2}) in {duration_ms}ms")

    async def mouse_scroll(self, x: int, y: int, dx: int, dy: int) -> InputResult:
        self.calls.append(("mouse_scroll", x, y, dx, dy))
        return InputResult(True, "mouse_scroll", f"scrolled at ({x}, {y}) by ({dx}, {dy})")

    async def key_type(self, text: str, delay_ms: int = 50) -> InputResult:
        self.calls.append(("key_type", text, delay_ms))
        return InputResult(True, "key_type", f"typed {len(text)} chars")

    async def key_press(self, key: str, action: KeyAction = KeyAction.PRESS) -> InputResult:
        self.calls.append(("key_press", key, action.value))
        return InputResult(True, "key_press", f"{action.value} {key}")

    async def key_combo(self, keys: str) -> InputResult:
        self.calls.append(("key_combo", keys))
        return InputResult(True, "key_combo", f"combo: {keys}")

    async def wait(self, duration_ms: int) -> InputResult:
        self.calls.append(("wait", duration_ms))
        await asyncio.sleep(duration_ms / 1000)
        return InputResult(True, "wait", f"waited {duration_ms}ms")

    async def open_app(self, bundle_id: str) -> InputResult:
        self.calls.append(("open_app", bundle_id))
        return InputResult(True, "open_app", f"opened {bundle_id}")

    async def focus_window(self, bundle: str, pid: int, window_id: int) -> InputResult:
        self.calls.append(("focus_window", bundle, pid, window_id))
        return InputResult(True, "focus_window", f"focused window {window_id}")


class MacOSInputBackend:
    def __init__(self):
        self.backend = None

    def _ensure_backend(self):
        if self.backend is None:
            self.backend = get_backend()

    def _check_denylist(self, bundle_id: str) -> None:
        denylist = {
            "com.apple.Passwords", "com.apple.keychainaccess",
            "com.apple.systempreferences", "com.apple.SystemPreferences",
            "com.apple.ActivityMonitor", "com.apple.KeychainAccess",
            "com.apple.SecurityAgent", "com.apple.authd",
        }
        if bundle_id in denylist:
            raise NativeError("skydive_input_denied", "Action blocked: target is on denylist")

    async def mouse_move(self, x: int, y: int, duration_ms: int = 500) -> InputResult:
        self._ensure_backend()
        # Use CGEvent to move mouse
        script = f'''
        tell application "System Events"
            set mouse location to {{{x}, {y}}}
        end tell
        '''
        result = await asyncio.to_thread(subprocess.run, ["osascript", "-e", script], capture_output=True, text=True, timeout=5)
        if result.returncode != 0:
            raise NativeError("skydive_input_failed", result.stderr)
        return InputResult(True, "mouse_move", f"moved to ({x}, {y}) in {duration_ms}ms")

    async def mouse_click(self, x: int, y: int, button: MouseButton = MouseButton.LEFT, count: int = 1) -> InputResult:
        self._ensure_backend()
        btn_map = {"left": "left", "right": "right", "middle": "middle"}
        btn = btn_map.get(button.value, "left")
        script = f'''
        tell application "System Events"
            repeat {count} times
                click at {{{x}, {y}}} using {btn}
            end repeat
        end tell
        '''
        result = await asyncio.to_thread(subprocess.run, ["osascript", "-e", script], capture_output=True, text=True, timeout=5)
        if result.returncode != 0:
            raise NativeError("skydive_input_failed", result.stderr)
        return InputResult(True, "mouse_click", f"{button.value} click at ({x}, {y}) x{count}")

    async def mouse_drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 500) -> InputResult:
        self._ensure_backend()
        script = f'''
        tell application "System Events"
            set startPos to {{{x1}, {y1}}}
            set endPos to {{{x2}, {y2}}}
            -- Drag implementation via mouse down/up
            set mouse location to startPos
            delay 0.05
            -- Simulate drag
            do shell script "cliclick dd:" & startPos[1] & "," & startPos[2] & " du:" & endPos[1] & "," & endPos[2]
        end tell
        '''
        # Fallback to cliclick if available, else use osascript
        try:
            await asyncio.to_thread(subprocess.run, ["cliclick", f"dd:{x1},{y1}", f"du:{x2},{y2}"], capture_output=True, timeout=5)
        except FileNotFoundError:
            result = await asyncio.to_thread(subprocess.run, ["osascript", "-e", script], capture_output=True, text=True, timeout=5)
            if result.returncode != 0:
                raise NativeError("skydive_input_failed", result.stderr)
        return InputResult(True, "mouse_drag", f"dragged from ({x1}, {y1}) to ({x2}, {y2}) in {duration_ms}ms")

    async def mouse_scroll(self, x: int, y: int, dx: int, dy: int) -> InputResult:
        self._ensure_backend()
        script = f'''
        tell application "System Events"
            set mouse location to {{{x}, {y}}}
            delay 0.05
            scroll wheel {dy} -- positive = up, negative = down
        end tell
        '''
        result = await asyncio.to_thread(subprocess.run, ["osascript", "-e", script], capture_output=True, text=True, timeout=5)
        if result.returncode != 0:
            raise NativeError("skydive_input_failed", result.stderr)
        return InputResult(True, "mouse_scroll", f"scrolled at ({x}, {y}) by ({dx}, {dy})")

    async def key_type(self, text: str, delay_ms: int = 50) -> InputResult:
        self._ensure_backend()
        escaped = _escape_applescript_text(text)
        script = f'''
        tell application "System Events"
            keystroke "{escaped}"
        end tell
        '''
        result = await asyncio.to_thread(subprocess.run, ["osascript", "-e", script], capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            raise NativeError("skydive_input_failed", result.stderr)
        return InputResult(True, "key_type", f"typed {len(text)} chars")

    async def key_press(self, key: str, action: KeyAction = KeyAction.PRESS) -> InputResult:
        self._ensure_backend()
        key_map = {
            "enter": "return", "escape": "escape", "tab": "tab",
            "space": "space", "up": "up arrow", "down": "down arrow",
            "left": "left arrow", "right": "right arrow",
        }
        if not _KEY_NAME.fullmatch(key.strip()):
            raise NativeError("skydive_input_denied", "Invalid key name")
        mapped = key_map.get(key.lower(), key.strip().lower())
        if action == KeyAction.PRESS:
            script = f'tell application "System Events" to key code {self._key_code(mapped)}'
        else:
            script = f'tell application "System Events" to key up {mapped}'
        result = await asyncio.to_thread(subprocess.run, ["osascript", "-e", script], capture_output=True, text=True, timeout=5)
        if result.returncode != 0:
            raise NativeError("skydive_input_failed", result.stderr)
        return InputResult(True, "key_press", f"{action.value} {key}")

    def _key_code(self, key: str) -> int:
        codes = {
            "return": 36, "escape": 53, "tab": 48, "space": 49,
            "up arrow": 126, "down arrow": 125, "left arrow": 123, "right arrow": 124,
        }
        return codes.get(key, 0)

    async def key_combo(self, keys: str) -> InputResult:
        self._ensure_backend()
        key_list = [k.strip() for k in keys.split(",") if k.strip()]
        key_map = {
            "cmd": "command down", "command": "command down",
            "ctrl": "control down", "control": "control down",
            "alt": "option down", "option": "option down",
            "shift": "shift down",
        }
        mods = []
        regular = []
        for k in key_list:
            if not _KEY_NAME.fullmatch(k):
                raise NativeError("skydive_input_denied", "Invalid key name")
            mapped = key_map.get(k.lower(), k.lower())
            if mapped.endswith(" down"):
                mods.append(mapped)
            else:
                regular.append(mapped)
        if len(regular) != 1:
            raise NativeError(
                "skydive_input_denied",
                "Key combo needs exactly one non-modifier key")
        using = f" using {{{', '.join(mods)}}}" if mods else ""
        script = (f'tell application "System Events" to '
                  f'keystroke "{_escape_applescript_text(regular[0])}"{using}')
        result = await asyncio.to_thread(subprocess.run, ["osascript", "-e", script], capture_output=True, text=True, timeout=5)
        if result.returncode != 0:
            raise NativeError("skydive_input_failed", result.stderr)
        return InputResult(True, "key_combo", f"combo: {keys}")

    async def wait(self, duration_ms: int) -> InputResult:
        await asyncio.sleep(duration_ms / 1000)
        return InputResult(True, "wait", f"waited {duration_ms}ms")

    async def open_app(self, bundle_id: str) -> InputResult:
        self._ensure_backend()
        _validate_bundle_id(bundle_id)
        self._check_denylist(bundle_id)
        script = f'tell application id "{bundle_id}" to activate'
        result = await asyncio.to_thread(subprocess.run, ["osascript", "-e", script], capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            raise NativeError("skydive_input_failed", result.stderr)
        return InputResult(True, "open_app", f"opened {bundle_id}")

    async def focus_window(self, bundle: str, pid: int, window_id: int) -> InputResult:
        self._ensure_backend()
        _validate_bundle_id(bundle)
        self._check_denylist(bundle)
        script = f'''
        tell application id "{bundle}"
            set index of window id {window_id} to 1
        end tell
        '''
        result = await asyncio.to_thread(subprocess.run, ["osascript", "-e", script], capture_output=True, text=True, timeout=5)
        if result.returncode != 0:
            raise NativeError("skydive_input_failed", result.stderr)
        return InputResult(True, "focus_window", f"focused window {window_id}")


async def create_input_backend() -> InputBackend:
    if not enabled():
        raise NativeError("skydive_input_disabled")
    if os.getenv("SKYDIVE_INPUT_BACKEND", "mock") == "mock":
        return MockInputBackend()
    return MacOSInputBackend()


def _tool(name: str, description: str, properties: dict, required: tuple, risk: str = "high") -> Tool:
    async def run(args: dict) -> str:
        if not enabled():
            return "ERROR: skydive_input_disabled"
        backend = await create_input_backend()
        try:
            method = getattr(backend, name)
            result = await method(**args)
            return f"OK: {result.details}"
        except NativeError as exc:
            return f"ERROR: {exc.code}" + (f"; {exc.action}" if exc.action else "")
        except Exception as exc:
            return f"ERROR: {type(exc).__name__}: {exc}"

    return Tool(name, description, properties, required, description, run, risk_level=risk)


TOOLS = {
    tool.name: tool for tool in [
        _tool("mouse_move", "Move mouse to coordinates",
              {"x": prop("integer", "X coordinate"), "y": prop("integer", "Y coordinate"),
               "duration_ms": prop("integer", "Move duration in ms")},
              ("x", "y")),
        _tool("mouse_click", "Click at coordinates",
              {"x": prop("integer", "X coordinate"), "y": prop("integer", "Y coordinate"),
               "button": prop("string", "left|right|middle"), "count": prop("integer", "Click count (1=single, 2=double)")},
              ("x", "y")),
        _tool("mouse_drag", "Drag from start to end coordinates",
              {"x1": prop("integer", "Start X"), "y1": prop("integer", "Start Y"),
               "x2": prop("integer", "End X"), "y2": prop("integer", "End Y"),
               "duration_ms": prop("integer", "Drag duration in ms")},
              ("x1", "y1", "x2", "y2")),
        _tool("mouse_scroll", "Scroll at coordinates",
              {"x": prop("integer", "X coordinate"), "y": prop("integer", "Y coordinate"),
               "dx": prop("integer", "Horizontal scroll"), "dy": prop("integer", "Vertical scroll")},
              ("x", "y", "dx", "dy")),
        _tool("key_type", "Type text",
              {"text": prop("string", "Text to type"),
               "delay_ms": prop("integer", "Delay between keystrokes in ms")},
              ("text",)),
        _tool("key_press", "Press or release a key",
              {"key": prop("string", "Key name (enter, escape, tab, space, up, down, left, right, etc.)"),
               "action": prop("string", "press|release")},
              ("key",)),
        _tool("key_combo", "Press key combination (e.g., cmd+c)",
              {"keys": prop("string", "Comma-separated key names (e.g., cmd,c)")},
              ("keys",)),
        _tool("wait", "Wait for specified duration",
              {"duration_ms": prop("integer", "Duration in milliseconds")},
              ("duration_ms",), risk="low"),
        _tool("open_app", "Open application by bundle ID",
              {"bundle_id": prop("string", "macOS bundle identifier (e.g., com.apple.TextEdit)")},
              ("bundle_id",)),
        _tool("focus_window", "Focus a specific window",
              {"bundle": prop("string", "Bundle ID"), "pid": prop("integer", "Process ID"),
               "window_id": prop("integer", "Window ID")},
              ("bundle", "pid", "window_id")),
    ]
}


if __name__ == "__main__":
    async def main():
        backend = await create_input_backend()
        print(f"Backend: {type(backend).__name__}")
        result = await backend.mouse_move(100, 100)
        print(result)
        result = await backend.key_type("Hello")
        print(result)
    asyncio.run(main())
