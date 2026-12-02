from __future__ import annotations

import asyncio
import plistlib
import re
from pathlib import Path
from typing import Any

from ..config import settings
from ..safety import ToolError
from .base import Tool, prop
from .fs import rel

Args = dict[str, Any]

APP_DIRS = [Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications"]

QUIT_DENY = {
    "loginwindow", "Dock", "Finder", "SystemUIServer", "WindowServer",
    "kernel_task", "launchd", "spindump", "sysdiagnose",
}

SCRIPT_BLOCK = re.compile(
    r"\b(rm\s|rm -|shred|sudo|doas|mkfs|fdisk|diskutil|shutdown|reboot|halt|"
    r"launchctl|killall|pkill\b|chown|chmod|passwd|tmutil|crontab|"
    r">\s*|curl\s.*\|)\b", re.I
)


def _escape_applescript(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _discover_apps() -> list[dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for d in APP_DIRS:
        if not d.is_dir():
            continue
        for app in sorted(d.glob("*.app")):
            name = app.stem
            info = app / "Contents" / "Info.plist"
            bundle_id = name
            display = name
            try:
                with info.open("rb") as f:
                    pl = plistlib.load(f)
                bundle_id = str(pl.get("CFBundleIdentifier", bundle_id))
                display = str(pl.get("CFBundleDisplayName") or pl.get("CFBundleName", display))
            except Exception:
                pass
            key = display.lower()
            if key not in found:
                found[key] = {"name": display, "path": str(app), "bundle_id": bundle_id}
    return sorted(found.values(), key=lambda a: a["name"])


async def _osascript(source: str, timeout: int = 30) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        "osascript", "-e", source,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()
        raise ToolError(f"AppleScript timed out after {timeout}s")
    return proc.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")


async def _open_app(name: str) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        "open", "-a", name,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), 30)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()
        raise ToolError(f"timed out launching {name}")
    return proc.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")


async def list_apps(a: Args) -> str:
    query = str(a.get("query") or "").lower()
    apps = await asyncio.to_thread(_discover_apps)
    if query:
        apps = [app for app in apps if query in app["name"].lower() or query in app["bundle_id"].lower()]
    if not apps:
        return "no matching applications found"
    lines = [f"{i + 1}. {app['name']}  ({app['bundle_id']})  [{app['path']}]" for i, app in enumerate(apps[:60])]
    return "\n".join(lines)


async def launch_app(a: Args) -> str:
    name = str(a["name"]).strip()
    if not name:
        raise ToolError("app name required")
    code, out, err = await _open_app(name)
    if code != 0:
        raise ToolError(f"failed to launch {name}: {err.strip() or out.strip()}")
    await asyncio.sleep(1.0)
    return f"Launched {name}"


async def focus_app(a: Args) -> str:
    name = str(a["name"]).strip()
    if not name:
        raise ToolError("app name required")
    source = f'tell application "{_escape_applescript(name)}" to activate'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to focus {name}: {err.strip() or out.strip()}")
    return f"Focused {name}"


async def quit_app(a: Args) -> str:
    name = str(a["name"]).strip()
    if not name:
        raise ToolError("app name required")
    if name.lower() in {d.lower() for d in QUIT_DENY}:
        raise ToolError(f"refusing to quit system-critical process: {name}")
    source = f'tell application "{_escape_applescript(name)}" to quit'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to quit {name}: {err.strip() or out.strip()}")
    return f"Quit {name}"


async def run_applescript(a: Args) -> str:
    source = str(a["script"]).strip()
    if not source:
        raise ToolError("script required")
    if SCRIPT_BLOCK.search(source):
        raise ToolError("AppleScript contains a blocked or destructive command")
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"AppleScript error: {err.strip() or out.strip()}")
    return out.strip() or "AppleScript ran successfully"


async def type_text(a: Args) -> str:
    text = str(a.get("text", ""))
    name = str(a.get("app") or "").strip()
    if name:
        await focus_app({"name": name})
        await asyncio.sleep(0.4)
    safe = _escape_applescript(text)
    source = f'tell application "System Events" to keystroke "{safe}"'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to type text: {err.strip() or out.strip()}")
    return "Typed text"


async def hotkey(a: Args) -> str:
    keys = [str(k).strip().lower() for k in a.get("keys", []) if str(k).strip()]
    if not keys:
        raise ToolError("keys required")
    modifier_map = {
        "cmd": "command down", "command": "command down",
        "opt": "option down", "option": "option down", "alt": "option down",
        "shift": "shift down", "ctrl": "control down", "control": "control down",
    }
    modifiers = [modifier_map[k] for k in keys if k in modifier_map]
    keys_only = [k for k in keys if k not in modifier_map]
    key_map = {
        "return": "return", "enter": "return", "tab": "tab", "space": "space",
        "delete": "delete", "backspace": "delete", "escape": "escape", "esc": "escape",
        "up": "up arrow", "down": "down arrow", "left": "left arrow", "right": "right arrow",
    }
    code_chars = [key_map.get(k, k) for k in keys_only]
    if not modifiers and not code_chars:
        raise ToolError("no valid keys")
    if modifiers and not code_chars:
        source = f'tell application "System Events" to key code {{}} using {{{", ".join(modifiers)}}}'
    else:
        key_list = ", ".join(f'key code {{{code_char}}}' for code_char in code_chars)
        source = f'tell application "System Events" to {{{key_list}}} using {{{", ".join(modifiers)}}}' if modifiers else f'tell application "System Events" to {{{key_list}}}'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"hotkey failed: {err.strip() or out.strip()}")
    return "Pressed hotkey"


async def click_menu(a: Args) -> str:
    app = str(a.get("app") or "").strip()
    menubar = str(a.get("menubar") or "").strip()
    menu = str(a.get("menu") or "").strip()
    item = str(a.get("item") or "").strip()
    if not app or not menubar or not menu or not item:
        raise ToolError("app, menubar, menu, and item are required")
    source = (
        f'tell application "System Events" to tell process "{_escape_applescript(app)}" '
        f'to click menu item "{_escape_applescript(item)}" of menu "{_escape_applescript(menu)}" '
        f'of menu bar item "{_escape_applescript(menubar)}" of menu bar 1'
    )
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"menu click failed: {err.strip() or out.strip()}")
    return "Clicked menu item"


async def get_windows(a: Args) -> str:
    app = str(a.get("app") or "").strip()
    if not app:
        raise ToolError("app name required")
    source = (
        f'tell application "System Events" to tell process "{_escape_applescript(app)}" '
        'to get the name of every window'
    )
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to list windows for {app}: {err.strip() or out.strip()}")
    return out.strip() or "no windows"


async def screenshot_app(a: Args) -> str:
    app = str(a.get("app") or "").strip()
    if app:
        await focus_app({"name": app})
        await asyncio.sleep(0.6)
    settings.screenshots.mkdir(parents=True, exist_ok=True)
    target = settings.screenshots / f"app-{int(asyncio.get_event_loop().time() * 1000)}.png"
    proc = await asyncio.create_subprocess_exec(
        "screencapture", "-x", str(target),
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    if proc.returncode != 0:
        raise ToolError(f"screenshot failed: {err.decode(errors='replace').strip()}")
    return f"Saved screenshot [file: {rel(target)}]"


def _guarded(run):
    async def wrapper(args: Args) -> str:
        if not settings.app_control:
            raise ToolError("universal app control is disabled (set APP_CONTROL=true in .env)")
        return await run(args)
    return wrapper


TOOLS = [
    Tool("list_apps", "discover installed macOS applications (.app bundles)", {"query": prop("string", "optional name filter")}, (), "discovering apps", _guarded(list_apps)),
    Tool("launch_app", "launch an installed macOS application by name", {"name": prop("string", "application name")}, ("name",), "launching app", _guarded(launch_app)),
    Tool("focus_app", "bring an application to the foreground", {"name": prop("string", "application name")}, ("name",), "focusing app", _guarded(focus_app)),
    Tool("quit_app", "quit an application (system-critical processes are protected)", {"name": prop("string", "application name")}, ("name",), "quitting app", _guarded(quit_app)),
    Tool("run_applescript", "run an AppleScript (destructive commands blocked)", {"script": prop("string", "AppleScript source")}, ("script",), "running AppleScript", _guarded(run_applescript)),
    Tool("type_text", "type text into the focused application", {"text": prop("string", "text to type"), "app": prop("string", "optional app to focus first")}, ("text",), "typing text", _guarded(type_text)),
    Tool("hotkey", "press a keyboard shortcut (e.g. cmd+space)", {"keys": prop("string", "keys like cmd, space, c")}, ("keys",), "pressing hotkey", _guarded(hotkey)),
    Tool("click_menu", "click a menu bar item via System Events UI scripting", {"app": prop("string", "application name"), "menubar": prop("string", "menu bar title e.g. File"), "menu": prop("string", "menu name"), "item": prop("string", "menu item")}, ("app", "menubar", "menu", "item"), "clicking menu", _guarded(click_menu)),
    Tool("get_windows", "list open windows of an application", {"app": prop("string", "application name")}, ("app",), "listing windows", _guarded(get_windows)),
    Tool("screenshot_app", "screenshot the screen (optionally focus an app first)", {"app": prop("string", "optional app to focus")}, (), "screenshotting", _guarded(screenshot_app)),
]
