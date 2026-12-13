from __future__ import annotations

import asyncio
import json
import plistlib
import re
import subprocess
import sys
from html import escape
import time
from pathlib import Path
from typing import Any

from ..config import settings
from ..safety import ToolError, is_protected_app
from .base import Tool, prop
from .fs import rel

Args = dict[str, Any]

APP_DIRS = [Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications"]
APP_CACHE_PATH = Path.home() / ".macagent" / "app_cache.json"
_APP_CACHE: list[dict[str, str]] | None = None
_APP_CACHE_TS: float = 0.0
APP_CACHE_TTL = 300.0

SCRIPT_BLOCK = re.compile(
    r"\b(rm\s|rm -|shred|sudo|doas|mkfs|fdisk|diskutil|shutdown|reboot|halt|"
    r"launchctl|killall|pkill\b|chown|chmod|passwd|tmutil|crontab|"
    r">\s*|curl\s.*\|)\b", re.I
)

# Common app name aliases for fuzzy matching
APP_ALIASES = {
    "notes": "Notes",
    "note": "Notes",
    "safari": "Safari",
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "firefox": "Firefox",
    "finder": "Finder",
    "terminal": "Terminal",
    "iterm": "iTerm",
    "iterm2": "iTerm",
    "vscode": "Visual Studio Code",
    "visual studio code": "Visual Studio Code",
    "code": "Visual Studio Code",
    "music": "Music",
    "itunes": "Music",
    "mail": "Mail",
    "messages": "Messages",
    "imessage": "Messages",
    "preview": "Preview",
    "textedit": "TextEdit",
    "calculator": "Calculator",
    "calendar": "Calendar",
    "contacts": "Contacts",
    "photos": "Photos",
    "maps": "Maps",
    "weather": "Weather",
    "clock": "Clock",
    "reminders": "Reminders",
    "tv": "TV",
    "podcasts": "Podcasts",
    "books": "Books",
    "face time": "FaceTime",
    "facetime": "FaceTime",
    "chess": "Chess",
    "dictation": "Dictation",
    "grab": "Grab",
    "disk utility": "Disk Utility",
    "activity monitor": "Activity Monitor",
    "keychain access": "Keychain Access",
    "console": "Console",
    "system information": "System Information",
    "system preferences": "System Settings",
    "system settings": "System Settings",
    "app store": "App Store",
    "store": "App Store",
}


def _normalize_app_name(name: str) -> str:
    """Normalize an app name for matching: strip .app, lowercase, trim."""
    name = name.strip()
    if name.lower().endswith(".app"):
        name = name[:-4]
    return name.strip()


def _resolve_app_name(name: str) -> str:
    """Resolve a user-provided app name to its actual .app bundle name via aliases."""
    key = _normalize_app_name(name).lower()
    if key in APP_ALIASES:
        return APP_ALIASES[key]
    return name


def _escape_applescript(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _load_app_cache() -> list[dict[str, str]] | None:
    """Load app cache from disk if it exists and is valid JSON."""
    try:
        if APP_CACHE_PATH.is_file():
            data = json.loads(APP_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
    except Exception:
        pass
    return None


def _save_app_cache(apps: list[dict[str, str]]) -> None:
    """Persist app cache to disk for cold-start speed."""
    try:
        APP_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        APP_CACHE_PATH.write_text(json.dumps(apps, indent=2), encoding="utf-8")
    except Exception:
        pass


def _discover_apps() -> list[dict[str, str]]:
    """Discover all installed .app bundles with detailed metadata (cached, TTL 300s)."""
    global _APP_CACHE, _APP_CACHE_TS
    now = time.time()
    if _APP_CACHE is not None and (now - _APP_CACHE_TS) < APP_CACHE_TTL:
        return _APP_CACHE
    # Try disk cache
    cached = _load_app_cache()
    if cached is not None and (now - _APP_CACHE_TS) < APP_CACHE_TTL:
        _APP_CACHE = cached
        _APP_CACHE_TS = now
        return _APP_CACHE
    # Re-discover
    found: dict[str, dict[str, str]] = {}
    for d in APP_DIRS:
        if not d.is_dir():
            continue
        for app in sorted(d.glob("*.app")):
            display = app.stem
            bundle_id = display
            version = ""
            category = ""
            try:
                info = app / "Contents" / "Info.plist"
                with info.open("rb") as f:
                    pl = plistlib.load(f)
                bundle_id = str(pl.get("CFBundleIdentifier", bundle_id))
                display = str(pl.get("CFBundleDisplayName") or pl.get("CFBundleName", display))
                version = str(pl.get("CFBundleShortVersionString", version))
                category = str(pl.get("LSApplicationCategoryType", category))
            except Exception:
                pass
            key = display.lower()
            if key not in found:
                found[key] = {
                    "name": display,
                    "bundle_id": bundle_id,
                    "path": str(app),
                    "version": version,
                    "category": category,
                }
    _APP_CACHE = sorted(found.values(), key=lambda a: a["name"].lower())
    _APP_CACHE_TS = now
    _save_app_cache(_APP_CACHE)
    return _APP_CACHE


async def refresh_apps(a: Args) -> str:
    """Force refresh the app discovery cache from disk."""
    global _APP_CACHE, _APP_CACHE_TS
    _APP_CACHE = None
    _APP_CACHE_TS = 0.0
    apps = await asyncio.to_thread(_discover_apps)
    return f"Refreshed app cache: {len(apps)} applications discovered"


async def _run(cmd: list[str], timeout: int = 30) -> tuple[int, str, str]:
    """Run a shell command with timeout and return (returncode, stdout, stderr)."""
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()
        raise ToolError(f"command timed out after {timeout}s: {' '.join(cmd)}")
    return proc.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")


async def _osascript(source: str, timeout: int = 30) -> tuple[int, str, str]:
    return await _run(["osascript", "-e", source], timeout)


async def _is_app_running(name: str) -> bool:
    """Check if an application process is currently running."""
    resolved = _resolve_app_name(name)
    source = f'tell application "System Events" to (name of every process) contains "{_escape_applescript(resolved)}"'
    code, out, _ = await _osascript(source, timeout=10)
    return code == 0 and "true" in out.lower()


async def _open_app(name: str) -> tuple[int, str, str]:
    """Launch an app using `open -a` with fallback to AppleScript activate."""
    resolved = _resolve_app_name(name)
    # Try `open -a` first
    code, out, err = await _run(["open", "-a", resolved], timeout=30)
    if code == 0:
        await asyncio.sleep(1.5)
        if await _is_app_running(resolved):
            return 0, out, err
    # Fallback: AppleScript activate
    source = f'tell application "{_escape_applescript(resolved)}" to activate'
    code2, out2, err2 = await _osascript(source, timeout=30)
    if code2 == 0:
        await asyncio.sleep(1.5)
        if await _is_app_running(resolved):
            return 0, out2, err2
    # Return the best error we have
    if code != 0:
        return code, out, err
    return code2, out2, err2


async def list_apps(a: Args) -> str:
    """List installed applications with structured metadata."""
    query = str(a.get("query") or "").lower()
    apps = await asyncio.to_thread(_discover_apps)
    if query:
        apps = [
            app for app in apps
            if query in app["name"].lower()
            or query in app["bundle_id"].lower()
            or query in app.get("category", "").lower()
        ]
    if not apps:
        return "no matching applications found"
    lines = []
    for i, app in enumerate(apps[:80], 1):
        parts = [f"{i}. {app['name']}"]
        if app.get("bundle_id"):
            parts.append(f"({app['bundle_id']})")
        if app.get("version"):
            parts.append(f"v{app['version']}")
        lines.append(" ".join(parts))
    return "\n".join(lines)


async def list_apps_json(a: Args) -> str:
    """Return installed applications as structured JSON for programmatic use."""
    query = str(a.get("query") or "").lower()
    apps = await asyncio.to_thread(_discover_apps)
    if query:
        apps = [
            app for app in apps
            if query in app["name"].lower()
            or query in app["bundle_id"].lower()
            or query in app.get("category", "").lower()
        ]
    result = []
    for app in apps:
        running = await _is_app_running(app["name"])
        result.append({
            "name": app["name"],
            "bundle_id": app.get("bundle_id", ""),
            "path": app.get("path", ""),
            "version": app.get("version", ""),
            "category": app.get("category", ""),
            "running": running,
        })
    return json.dumps(result, indent=2)


async def launch_app(a: Args) -> str:
    """Launch an application by name with retry and verification."""
    name = str(a["name"]).strip()
    if not name:
        raise ToolError("app name required")
    resolved = _resolve_app_name(name)
    if await _is_app_running(resolved):
        return f"{resolved} is already running"
    code, out, err = await _open_app(resolved)
    if code != 0:
        raise ToolError(f"failed to launch {resolved}: {err.strip() or out.strip()}")
    await asyncio.sleep(1.0)
    if not await _is_app_running(resolved):
        raise ToolError(f"launched {resolved} but process not detected")
    return f"Launched {resolved}"


async def focus_app(a: Args) -> str:
    """Bring an application to the foreground."""
    name = str(a["name"]).strip()
    if not name:
        raise ToolError("app name required")
    resolved = _resolve_app_name(name)
    if not await _is_app_running(resolved):
        # Try to launch first if not running
        await launch_app({"name": resolved})
        await asyncio.sleep(1.0)
    source = f'tell application "{_escape_applescript(resolved)}" to activate'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to focus {resolved}: {err.strip() or out.strip()}")
    return f"Focused {resolved}"


async def quit_app(a: Args) -> str:
    """Quit an application (system-critical processes are protected)."""
    name = str(a["name"]).strip()
    if not name:
        raise ToolError("app name required")
    resolved = _resolve_app_name(name)
    if is_protected_app(resolved):
        raise ToolError(f"refusing to quit system-critical process: {resolved}")
    if not await _is_app_running(resolved):
        return f"{resolved} is not running"
    source = f'tell application "{_escape_applescript(resolved)}" to quit'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to quit {resolved}: {err.strip() or out.strip()}")
    await asyncio.sleep(1.0)
    return f"Quit {resolved}"


async def get_running_apps(a: Args) -> str:
    """List currently running applications."""
    source = 'tell application "System Events" to name of every process whose background only is false'
    code, out, err = await _osascript(source, timeout=15)
    if code != 0:
        raise ToolError(f"failed to list running apps: {err.strip() or out.strip()}")
    names = [n.strip() for n in out.strip().split(",") if n.strip()]
    # Filter out system processes
    known = {a["name"] for a in await asyncio.to_thread(_discover_apps)}
    user_apps = [n for n in names if n in known or n not in {"WindowServer", "loginwindow", "Dock", "SystemUIServer"}]
    if not user_apps:
        return "no user applications running"
    lines = [f"{i + 1}. {n}" for i, n in enumerate(sorted(user_apps))]
    return "\n".join(lines)


async def app_info(a: Args) -> str:
    """Get detailed information about a specific installed application."""
    name = str(a["name"]).strip()
    if not name:
        raise ToolError("app name required")
    resolved = _resolve_app_name(name)
    apps = await asyncio.to_thread(_discover_apps)
    app = next((a for a in apps if a["name"].lower() == resolved.lower()), None)
    if not app:
        # Try fuzzy contains match
        matches = [a for a in apps if resolved.lower() in a["name"].lower()]
        if len(matches) == 1:
            app = matches[0]
        elif len(matches) > 1:
            names = ", ".join(m["name"] for m in matches[:10])
            raise ToolError(f"multiple apps match '{name}': {names}. Please be more specific.")
        else:
            raise ToolError(f"application not found: {name}")
    running = await _is_app_running(app["name"])
    lines = [
        f"Name: {app['name']}",
        f"Bundle ID: {app.get('bundle_id', 'N/A')}",
        f"Version: {app.get('version', 'N/A')}",
        f"Category: {app.get('category', 'N/A')}",
        f"Path: {app.get('path', 'N/A')}",
        f"Running: {running}",
    ]
    return "\n".join(lines)


async def run_applescript(a: Args) -> str:
    """Run an AppleScript (destructive commands blocked)."""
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
    """Type text into the focused application."""
    text = str(a.get("text", ""))
    name = str(a.get("app") or "").strip()
    if name:
        await focus_app({"name": name})
        await asyncio.sleep(0.5)
    safe = _escape_applescript(text)
    source = f'tell application "System Events" to keystroke "{safe}"'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to type text: {err.strip() or out.strip()}")
    return "Typed text"


async def hotkey(a: Args) -> str:
    """Press a keyboard shortcut (e.g. cmd+space)."""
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
    """Click a menu bar item via System Events UI scripting."""
    app = str(a.get("app") or "").strip()
    menubar = str(a.get("menubar") or "").strip()
    menu = str(a.get("menu") or "").strip()
    item = str(a.get("item") or "").strip()
    if not app or not menubar or not menu or not item:
        raise ToolError("app, menubar, menu, and item are required")
    resolved = _resolve_app_name(app)
    source = (
        f'tell application "System Events" to tell process "{_escape_applescript(resolved)}" '
        f'to click menu item "{_escape_applescript(item)}" of menu "{_escape_applescript(menu)}" '
        f'of menu bar item "{_escape_applescript(menubar)}" of menu bar 1'
    )
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"menu click failed: {err.strip() or out.strip()}")
    return "Clicked menu item"


async def get_windows(a: Args) -> str:
    """List open windows of an application."""
    app = str(a.get("app") or "").strip()
    if not app:
        raise ToolError("app name required")
    resolved = _resolve_app_name(app)
    source = (
        f'tell application "System Events" to tell process "{_escape_applescript(resolved)}" '
        'to get the name of every window'
    )
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to list windows for {resolved}: {err.strip() or out.strip()}")
    return out.strip() or "no windows"


async def screenshot_app(a: Args) -> str:
    """Screenshot the screen (optionally focus an app first)."""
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


async def open_url(a: Args) -> str:
    """Open a URL in the default browser or a specific application."""
    url = str(a.get("url") or "").strip()
    app = str(a.get("app") or "").strip()
    if not url:
        raise ToolError("url required")
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    if app:
        resolved = _resolve_app_name(app)
        source = f'tell application "{_escape_applescript(resolved)}" to open location "{_escape_applescript(url)}"'
        code, out, err = await _osascript(source)
        if code != 0:
            # Fallback to default open
            code2, out2, err2 = await _run(["open", url], timeout=30)
            if code2 != 0:
                raise ToolError(f"failed to open {url} in {resolved}: {err.strip() or out.strip()}")
            return f"Opened {url} (fallback to default browser)"
        return f"Opened {url} in {resolved}"
    else:
        code, out, err = await _run(["open", url], timeout=30)
        if code != 0:
            raise ToolError(f"failed to open {url}: {err.strip() or out.strip()}")
        return f"Opened {url}"


async def battery_status(a: Args) -> str:
    """Get current battery percentage and charging state."""
    code, out, err = await _run(["pmset", "-g", "batt"], timeout=15)
    if code != 0:
        raise ToolError(f"failed to read battery status: {err.strip() or out.strip()}")
    # Parse output like: "Now drawing from 'AC Power'\n-InternalBattery-0 87%; charging; 4:30 remaining"
    lines = out.strip().splitlines()
    result_lines = []
    for line in lines:
        if "%" in line:
            # Extract percentage
            pct_match = re.search(r"(\d+)%", line)
            pct = pct_match.group(1) + "%" if pct_match else "unknown"
            charging = "charging" if "charging" in line.lower() else ("discharging" if "discharging" in line.lower() else "on AC")
            time_match = re.search(r"(\d+:\d+) remaining", line)
            time_rem = time_match.group(1) if time_match else ""
            result_lines.append(f"Battery: {pct} ({charging})" + (f", {time_rem} remaining" if time_rem else ""))
    if not result_lines:
        # Fallback: try to parse any percentage in output
        pct_match = re.search(r"(\d+)%", out)
        if pct_match:
            result_lines.append(f"Battery: {pct_match.group(1)}%")
        else:
            result_lines.append("Battery status unavailable")
    return "\n".join(result_lines)


async def system_info(a: Args) -> str:
    """Get basic macOS system information."""
    parts = []
    # macOS version
    code, out, _ = await _run(["sw_vers"], timeout=10)
    if code == 0:
        for line in out.strip().splitlines():
            if line.startswith("ProductName:"):
                parts.append(f"macOS: {line.split(':', 1)[1].strip()}")
            elif line.startswith("ProductVersion:"):
                parts.append(f"Version: {line.split(':', 1)[1].strip()}")
            elif line.startswith("BuildVersion:"):
                parts.append(f"Build: {line.split(':', 1)[1].strip()}")
    # Hardware model
    code, out, _ = await _run(["sysctl", "-n", "hw.model"], timeout=10)
    if code == 0 and out.strip():
        parts.append(f"Model: {out.strip()}")
    # Processor
    code, out, _ = await _run(["sysctl", "-n", "machdep.cpu.brand_string"], timeout=10)
    if code == 0 and out.strip():
        parts.append(f"Processor: {out.strip()}")
    # Memory
    code, out, _ = await _run(["sysctl", "-n", "hw.memsize"], timeout=10)
    if code == 0 and out.strip():
        try:
            mem_gb = int(out.strip()) // (1024 ** 3)
            parts.append(f"Memory: {mem_gb} GB")
        except ValueError:
            pass
    if not parts:
        raise ToolError("could not retrieve system information")
    return "\n".join(parts)


CLIPBOARD_HISTORY_PATH = Path.home() / ".macagent" / "clipboard_history.json"
CLIPBOARD_HISTORY_MAX = 10


def _load_clipboard_history() -> list[str]:
    try:
        if CLIPBOARD_HISTORY_PATH.is_file():
            data = json.loads(CLIPBOARD_HISTORY_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
    except Exception:
        pass
    return []


def _save_clipboard_history(history: list[str]) -> None:
    try:
        CLIPBOARD_HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        CLIPBOARD_HISTORY_PATH.write_text(json.dumps(history[-CLIPBOARD_HISTORY_MAX:], indent=2), encoding="utf-8")
    except Exception:
        pass


async def clipboard_read(a: Args) -> str:
    """Read current clipboard text via pbpaste."""
    code, out, err = await _run(["pbpaste"], timeout=10)
    if code != 0:
        raise ToolError(f"failed to read clipboard: {err.strip() or out.strip()}")
    text = out.strip()
    if text:
        history = _load_clipboard_history()
        if text not in history:
            history.append(text)
            _save_clipboard_history(history)
    return text or "(clipboard is empty)"


async def clipboard_write(a: Args) -> str:
    """Write text to clipboard via pbcopy."""
    text = str(a.get("text", ""))
    if not text:
        raise ToolError("text required")
    proc = await asyncio.create_subprocess_exec(
        "pbcopy",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, err = await asyncio.wait_for(proc.communicate(text.encode("utf-8")), 10)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()
        raise ToolError("clipboard write timed out")
    if proc.returncode != 0:
        raise ToolError(f"failed to write clipboard: {err.decode(errors='replace').strip()}")
    history = _load_clipboard_history()
    if text not in history:
        history.append(text)
        _save_clipboard_history(history)
    return f"Copied {len(text)} chars to clipboard"


async def clipboard_history_list(a: Args) -> str:
    """Return last 10 clipboard entries."""
    history = _load_clipboard_history()
    if not history:
        return "clipboard history is empty"
    lines = [f"{i + 1}. {h[:100]}" for i, h in enumerate(history[-CLIPBOARD_HISTORY_MAX:])]
    return "\n".join(lines)


async def clipboard_history_clear(a: Args) -> str:
    """Clear stored clipboard history."""
    try:
        if CLIPBOARD_HISTORY_PATH.is_file():
            CLIPBOARD_HISTORY_PATH.unlink()
    except Exception:
        pass
    return "clipboard history cleared"


async def volume_get(a: Args) -> str:
    """Get current system volume (0-100)."""
    source = 'get volume settings'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to get volume: {err.strip() or out.strip()}")
    # Output like: "output volume: 50, input volume: 75, alert volume: 100, output muted: false"
    import re as _re
    match = _re.search(r"output volume:\s*(\d+)", out)
    vol = match.group(1) if match else "unknown"
    muted = "muted" if "output muted: true" in out else "unmuted"
    return f"Volume: {vol}% ({muted})"


async def volume_set(a: Args) -> str:
    """Set system volume (0-100)."""
    level = int(a.get("level", 0))
    if level < 0 or level > 100:
        raise ToolError("volume level must be 0-100")
    source = f'set volume output volume {level}'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to set volume: {err.strip() or out.strip()}")
    return f"Volume set to {level}%"


async def volume_mute(a: Args) -> str:
    """Mute system volume."""
    source = 'set volume output muted true'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to mute: {err.strip() or out.strip()}")
    return "Volume muted"


async def volume_unmute(a: Args) -> str:
    """Unmute system volume."""
    source = 'set volume output muted false'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to unmute: {err.strip() or out.strip()}")
    return "Volume unmuted"


async def brightness_get(a: Args) -> str:
    """Get display brightness (0-100)."""
    code, out, err = await _run(["osascript", "-e", "get brightness of (get (every display))"], timeout=10)
    if code != 0:
        # Fallback: try brightness command
        code2, out2, err2 = await _run(["brightness", "-l"], timeout=10)
        if code2 != 0:
            raise ToolError("could not read brightness")
        import re as _re
        match = _re.search(r"brightness\s+([\d.]+)", out2)
        val = float(match.group(1)) if match else 0
        return f"Brightness: {int(val * 100)}%"
    # osascript returns 0-1 range typically
    try:
        val = float(out.strip())
        return f"Brightness: {int(val * 100)}%"
    except ValueError:
        return f"Brightness: {out.strip()}"


async def brightness_set(a: Args) -> str:
    """Set display brightness (0-100)."""
    level = int(a.get("level", 50))
    if level < 0 or level > 100:
        raise ToolError("brightness level must be 0-100")
    val = level / 100.0
    # Try brightness CLI first
    code, out, err = await _run(["brightness", str(val)], timeout=10)
    if code == 0:
        return f"Brightness set to {level}%"
    # Fallback to osascript
    source = f'tell application "System Events" to set brightness of (get (every display)) to {val}'
    code2, out2, err2 = await _osascript(source)
    if code2 != 0:
        raise ToolError(f"failed to set brightness: {err2.strip() or out2.strip()}")
    return f"Brightness set to {level}%"


async def dark_mode_toggle(a: Args) -> str:
    """Toggle dark mode on/off."""
    source = 'tell application "System Events" to tell appearance preferences to set dark mode to not dark mode'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to toggle dark mode: {err.strip() or out.strip()}")
    return "Dark mode toggled"


async def focus_mode_set(a: Args) -> str:
    """Set Do Not Disturb / Focus mode on or off."""
    on = bool(a.get("on", True))
    state = "on" if on else "off"
    source = f'tell application "System Events" to set do not disturb to {state}'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to set focus mode: {err.strip() or out.strip()}")
    return f"Focus mode {state}"


async def media_play_pause(a: Args) -> str:
    """Play/pause current media."""
    source = 'tell application "System Events" to key code 163'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to play/pause: {err.strip() or out.strip()}")
    return "Play/pause toggled"


async def media_next(a: Args) -> str:
    """Skip to next track."""
    source = 'tell application "System Events" to key code 164'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to next track: {err.strip() or out.strip()}")
    return "Next track"


async def media_previous(a: Args) -> str:
    """Go to previous track."""
    source = 'tell application "System Events" to key code 165'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to previous track: {err.strip() or out.strip()}")
    return "Previous track"


async def media_now_playing(a: Args) -> str:
    """Get currently playing track and app."""
    source = 'tell application "System Events" to name of every process whose name is "Music" or name is "Spotify"'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to get now playing: {err.strip() or out.strip()}")
    apps = [n.strip() for n in out.strip().split(",") if n.strip()]
    if not apps:
        return "No media app currently playing"
    return f"Media app(s) running: {', '.join(apps)}"


async def cpu_memory_top(a: Args) -> str:
    """Return top n processes by CPU or RAM usage."""
    n = max(1, min(int(a.get("n", 5)), 20))
    sort_by = str(a.get("sort", "cpu")).lower()
    key = "-%cpu" if sort_by == "cpu" else "-%mem"
    code, out, err = await _run(["ps", "axr", "-o", "pid,%cpu,%mem,comm", key, "-r", "-k", "comm", "head", str(n)], timeout=15)
    if code != 0:
        # Fallback: plain ps then sort
        code2, out2, err2 = await _run(["ps", "ax", "-o", "pid,%cpu,%mem,comm"], timeout=15)
        if code2 != 0:
            raise ToolError(f"failed to get process list: {err2.strip() or out2.strip()}")
        lines = out2.strip().splitlines()[1:]
        parsed = []
        for ln in lines:
            parts = ln.split(None, 3)
            if len(parts) >= 4:
                try:
                    parsed.append((float(parts[1]), float(parts[2]), parts[0], parts[3]))
                except ValueError:
                    pass
        parsed.sort(reverse=True)
        top = parsed[:n]
        lines = [f"  PID  CPU%  MEM%  COMMAND"]
        for cpu, mem, pid, comm in top:
            lines.append(f"{pid:>5} {cpu:>5.1f} {mem:>5.1f}  {comm}")
        return "\n".join(lines) if lines else "no processes"
    return out.strip() or "no processes"


async def disk_usage_breakdown(a: Args) -> str:
    """Show disk usage via df -h plus largest folders in home."""
    code, out, err = await _run(["df", "-h"], timeout=10)
    if code != 0:
        raise ToolError(f"failed to read disk usage: {err.strip() or out.strip()}")
    lines = [out.strip()]
    lines.append("")
    lines.append("Largest folders in home:")
    code2, out2, err2 = await _run(["du", "-sh", str(Path.home()) + "/*"], timeout=30)
    if code2 == 0:
        home_lines = out2.strip().splitlines()
        home_lines.sort(reverse=True)
        lines.extend(home_lines[:10])
    return "\n".join(lines)


async def network_status(a: Args) -> str:
    """Show active network interface, IP, and VPN state."""
    code, out, err = await _run(["ifconfig"], timeout=10)
    if code != 0:
        raise ToolError(f"failed to read network status: {err.strip() or out.strip()}")
    result_lines = []
    current_iface = None
    for line in out.splitlines():
        if line and not line.startswith((" ", "\t")):
            current_iface = line.split(":")[0]
        if "inet " in line and current_iface:
            parts = line.split()
            for i, p in enumerate(parts):
                if p == "inet" and i + 1 < len(parts):
                    ip = parts[i + 1]
                    result_lines.append(f"{current_iface}: {ip}")
    # Check Tailscale
    code_ts, out_ts, _ = await _run(["tailscale", "status"], timeout=10)
    if code_ts == 0 and out_ts.strip():
        result_lines.append("")
        result_lines.append("Tailscale: active")
        for ln in out_ts.strip().splitlines()[:5]:
            result_lines.append(f"  {ln}")
    else:
        result_lines.append("")
        result_lines.append("Tailscale: not running")
    return "\n".join(result_lines) if result_lines else "no network interfaces found"


async def window_tile_left(a: Args) -> str:
    """Tile the front window to the left half of the screen."""
    source = ('tell application "System Events" to tell (first process whose frontmost is true) '
              'to set position of window 1 to {0, 0} and size of window 1 to {960, 1080}')
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to tile window left: {err.strip() or out.strip()}")
    return "Window tiled left"


async def window_tile_right(a: Args) -> str:
    """Tile the front window to the right half of the screen."""
    source = ('tell application "System Events" to tell (first process whose frontmost is true) '
              'to set position of window 1 to {960, 0} and size of window 1 to {960, 1080}')
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to tile window right: {err.strip() or out.strip()}")
    return "Window tiled right"


async def window_maximize(a: Args) -> str:
    """Maximize the front window."""
    source = ('tell application "System Events" to tell (first process whose frontmost is true) '
              'to set size of window 1 to {1920, 1080}')
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to maximize window: {err.strip() or out.strip()}")
    return "Window maximized"


async def window_minimize(a: Args) -> str:
    """Minimize the front window."""
    source = 'tell application "System Events" to perform action "AXMinimize" of (attribute "AXFocusedWindow" of (first process whose frontmost is true))'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to minimize window: {err.strip() or out.strip()}")
    return "Window minimized"


async def window_close_active(a: Args) -> str:
    """Close the front window."""
    source = 'tell application "System Events" to perform action "AXPress" of (attribute "AXCloseButton" of (attribute "AXFocusedWindow" of (first process whose frontmost is true)))'
    code, out, err = await _osascript(source)
    if code != 0:
        raise ToolError(f"failed to close window: {err.strip() or out.strip()}")
    return "Window closed"


async def git_status(a: Args) -> str:
    """Show git status for a repository path."""
    repo_path = str(a.get("repo_path") or ".").strip()
    code, out, err = await _run(["git", "-C", repo_path, "status", "--short"], timeout=15)
    if code != 0:
        raise ToolError(f"git status failed: {err.strip() or out.strip()}")
    return out.strip() or "working tree clean"


async def git_log(a: Args) -> str:
    """Show recent git log for a repository path."""
    repo_path = str(a.get("repo_path") or ".").strip()
    n = max(1, min(int(a.get("n", 5)), 20))
    code, out, err = await _run(["git", "-C", repo_path, "log", f"-{n}", "--oneline"], timeout=15)
    if code != 0:
        raise ToolError(f"git log failed: {err.strip() or out.strip()}")
    return out.strip() or "no commits"


async def open_in_vscode(a: Args) -> str:
    """Open a path in Visual Studio Code."""
    path = str(a.get("path") or ".").strip()
    code, out, err = await _run(["open", "-a", "Visual Studio Code", path], timeout=15)
    if code != 0:
        raise ToolError(f"failed to open in VS Code: {err.strip() or out.strip()}")
    return f"Opened {path} in Visual Studio Code"


WORKFLOWS_PATH = Path(__file__).resolve().parent.parent.parent / "workflows.json"
_WORKFLOWS_CACHE: list[dict] | None = None


def _load_workflows() -> list[dict]:
    """Load workflows from workflows.json."""
    global _WORKFLOWS_CACHE
    if _WORKFLOWS_CACHE is not None:
        return _WORKFLOWS_CACHE
    try:
        if WORKFLOWS_PATH.is_file():
            data = json.loads(WORKFLOWS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                _WORKFLOWS_CACHE = data
                return _WORKFLOWS_CACHE
    except Exception:
        pass
    _WORKFLOWS_CACHE = []
    return []


async def custom_workflow_run(a: Args) -> str:
    """Run a named custom workflow from workflows.json."""
    name = str(a.get("name") or "").strip()
    if not name:
        raise ToolError("workflow name required")
    workflows = _load_workflows()
    wf = next((w for w in workflows if w.get("name", "").lower() == name.lower()), None)
    if not wf:
        available = ", ".join(w.get("name", "") for w in workflows[:10])
        raise ToolError(f"workflow not found: {name}. Available: {available}")
    results = []
    for step in wf.get("steps", []):
        tool_name = step.get("tool")
        tool_input = step.get("input", {})
        tool = TOOLS.get(tool_name)
        if tool is None:
            results.append(f"  SKIP {tool_name}: unknown tool")
            continue
        try:
            obs = await tool.run(tool_input)
            results.append(f"  OK   {tool_name}: {obs[:80]}")
        except ToolError as exc:
            results.append(f"  FAIL {tool_name}: {exc}")
        except Exception as exc:
            results.append(f"  FAIL {tool_name}: {type(exc).__name__}: {exc}")
    report = "\n".join(results) if results else "no steps executed"
    return f"Workflow '{wf['name']}' executed:\n{report}"


async def reload_workflows(a: Args) -> str:
    """Reload workflows from workflows.json."""
    global _WORKFLOWS_CACHE
    _WORKFLOWS_CACHE = None
    workflows = _load_workflows()
    return f"Reloaded {len(workflows)} workflows"


_CREATE_NOTE_SCRIPT = """on run argv
    set noteTitle to text 7 thru -1 of item 1 of argv
    set noteBody to item 2 of argv
    tell application id "com.apple.Notes"
        set targetFolder to default folder of default account
        make new note at targetFolder with properties {name:noteTitle, body:noteBody}
    end tell
end run
"""


async def create_note(a: Args) -> str:
    """Create a new note only, in the default Notes folder after review."""
    if sys.platform != "darwin":
        raise ToolError("Creating Apple Notes requires macOS.")
    title = str(a.get("title", "")).strip()
    content = str(a.get("content", ""))
    if not title or len(title) > 120 or any(ord(ch) < 32 for ch in title):
        raise ToolError("Provide a one-line note title of 1–120 characters.")
    try:
        content_size = len(content.encode("utf-8"))
        title.encode("utf-8")
    except UnicodeError:
        raise ToolError("Note title and body must be valid UTF-8.") from None
    if content_size > 8192 or "\x00" in content:
        raise ToolError("Note body must be UTF-8 text of at most 8 KiB, with no NUL characters.")
    body = f"<div><b>{escape(title)}</b></div><div>" + "<br>".join(
        escape(line) for line in content.split("\n")
    ) + "</div>"
    try:
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/osascript", "-", "title:" + title, body,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        raise ToolError("Apple Notes automation could not be started.") from None
    try:
        await asyncio.wait_for(proc.communicate(_CREATE_NOTE_SCRIPT.encode("utf-8")), timeout=10)
    except (TimeoutError, asyncio.CancelledError) as error:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()
        if isinstance(error, asyncio.CancelledError):
            raise
        raise ToolError("Apple Notes did not respond; check Notes before retrying.") from None
    if proc.returncode != 0:
        raise ToolError("Could not create the note. Check Notes, its default account, and macOS Automation permissions.")
    return "Created a note in the default Apple Notes folder."


def _guarded(run):
    async def wrapper(args: Args) -> str:
        if not settings.app_control:
            raise ToolError("universal app control is disabled (set APP_CONTROL=true in .env)")
        return await run(args)
    return wrapper


TOOLS = [
    Tool("list_apps", "USE when user asks to list, enumerate, or discover installed macOS applications. DO NOT use for launching, quitting, or controlling apps. Returns app names, bundle IDs, versions, categories, and running status.", {"query": prop("string", "optional name/category filter")}, (), "discovering apps", _guarded(list_apps)),
    Tool("list_apps_json", "USE when user wants structured JSON list of installed apps with running status. DO NOT use for launching or quitting apps.", {"query": prop("string", "optional filter")}, (), "discovering apps", _guarded(list_apps_json)),
    Tool("create_note", "Create a new Apple Note in the user's default folder. Desktop only; requires review and approval.", {"title": prop("string", "note title, 1–120 characters"), "content": prop("string", "note body, plain text up to 8 KiB")}, ("title", "content"), "creating Apple Note", _guarded(create_note), risk_level="high"),
    Tool("launch_app", "USE when user asks to open, launch, or start a macOS application by name. DO NOT use for quitting or bringing to front (use focus_app instead). Supports fuzzy name matching (e.g. 'notes' -> 'Notes').", {"name": prop("string", "application name")}, ("name",), "launching app", _guarded(launch_app)),
    Tool("focus_app", "USE when user asks to bring an application to the foreground or make it the active window. DO NOT use for launching (use launch_app if not running) or quitting.", {"name": prop("string", "application name")}, ("name",), "focusing app", _guarded(focus_app)),
    Tool("quit_app", "USE when user asks to quit or close a macOS application. System-critical processes (loginwindow, Dock, Finder, WindowServer, kernel_task, etc.) are protected and cannot be quit. Requires iPhone approval.", {"name": prop("string", "application name")}, ("name",), "quitting app", _guarded(quit_app), risk_level="high"),
    Tool("get_running_apps", "USE when user asks which applications are currently running. Returns list of user applications (excludes system processes). DO NOT use for launching or quitting.", {}, (), "listing running apps", _guarded(get_running_apps)),
    Tool("app_info", "USE when user wants detailed information about a specific installed application (bundle ID, version, path, running status). DO NOT use for launching or quitting.", {"name": prop("string", "application name")}, ("name",), "getting app info", _guarded(app_info)),
    Tool("run_applescript", "USE when user asks to run AppleScript for macOS automation. Destructive commands (rm, sudo, shutdown, diskutil, etc.) are blocked. DO NOT use for file operations or shell commands.", {"script": prop("string", "AppleScript source")}, ("script",), "running AppleScript", _guarded(run_applescript)),
    Tool("type_text", "USE when user wants to type text into the currently focused application. Optionally focus an app first by passing app name. DO NOT use for keyboard shortcuts (use hotkey instead).", {"text": prop("string", "text to type"), "app": prop("string", "optional app to focus first")}, ("text",), "typing text", _guarded(type_text)),
    Tool("hotkey", "USE when user asks to press a keyboard shortcut or key combination (e.g. cmd+space, cmd+c, cmd+v). DO NOT use for typing text (use type_text instead).", {"keys": prop("string", "keys like cmd, space, c")}, ("keys",), "pressing hotkey", _guarded(hotkey)),
    Tool("click_menu", "USE when user asks to click a menu bar item in an application (e.g. 'File > Save' in TextEdit). Requires app, menubar, menu, and item names. DO NOT use for clicking buttons inside windows.", {"app": prop("string", "application name"), "menubar": prop("string", "menu bar title e.g. File"), "menu": prop("string", "menu name"), "item": prop("string", "menu item")}, ("app", "menubar", "menu", "item"), "clicking menu", _guarded(click_menu)),
    Tool("get_windows", "USE when user asks to list open windows of an application. DO NOT use for window management (tiling, minimizing, closing).", {"app": prop("string", "application name")}, ("app",), "listing windows", _guarded(get_windows)),
    Tool("screenshot_app", "USE when user asks to take a screenshot of the screen. Optionally focus an app first. Saves to workspace/screenshots/. DO NOT use for capturing specific regions.", {"app": prop("string", "optional app to focus")}, (), "screenshotting", _guarded(screenshot_app)),
    Tool("open_url", "USE when user asks to open a URL in the default browser or a specific application. DO not use for web search (use web_search instead).", {"url": prop("string", "URL to open"), "app": prop("string", "optional app to open URL in")}, ("url",), "opening URL", _guarded(open_url)),
    Tool("battery_status", "USE when user asks about battery percentage, charging state, or time remaining. Returns current battery level and charging status via pmset.", {}, (), "checking battery", _guarded(battery_status)),
    Tool("system_info", "USE when user asks about macOS system information (OS version, model, processor, memory). DO NOT use for battery, disk, or network status (use battery_status, disk_usage_breakdown, network_status instead).", {}, (), "getting system info", _guarded(system_info)),
    Tool("refresh_apps", "USE when user installs a new app and wants the app cache refreshed. Forces re-discovery of all .app bundles from disk.", {}, (), "refreshing app cache", _guarded(refresh_apps)),
    Tool("clipboard_read", "USE when user asks to read the current clipboard contents via pbpaste. DO NOT use for writing to clipboard.", {}, (), "reading clipboard", clipboard_read),
    Tool("clipboard_write", "USE when user asks to copy text to the clipboard via pbcopy. Requires 'text' argument. DO NOT use for reading clipboard.", {"text": prop("string", "text to copy")}, ("text",), "writing clipboard", clipboard_write),
    Tool("clipboard_history_list", "USE when user asks to view recent clipboard history (last 10 entries). DO NOT use for reading current clipboard or writing to clipboard.", {}, (), "listing clipboard history", clipboard_history_list),
    Tool("clipboard_history_clear", "USE when user asks to clear the stored clipboard history. DO NOT use for reading or writing clipboard.", {}, (), "clearing clipboard history", clipboard_history_clear),
    Tool("volume_get", "USE when user asks for current system volume level (0-100) or mute state. Returns volume percentage and whether muted.", {}, (), "getting volume", volume_get),
    Tool("volume_set", "USE when user asks to set system volume to a specific level. Requires 'level' argument (0-100). DO NOT use for mute/unmute (use volume_mute/volume_unmute).", {"level": prop("integer", "volume level 0-100")}, ("level",), "setting volume", volume_set),
    Tool("volume_mute", "USE when user asks to mute system volume. DO NOT use for setting volume level.", {}, (), "muting volume", volume_mute),
    Tool("volume_unmute", "USE when user asks to unmute system volume. DO NOT use for setting volume level.", {}, (), "unmuting volume", volume_unmute),
    Tool("brightness_get", "USE when user asks for current display brightness percentage. May require 'brightness' CLI tool. DO NOT use for setting brightness.", {}, (), "getting brightness", brightness_get),
    Tool("brightness_set", "USE when user asks to set display brightness level. Requires 'level' argument (0-100). May require 'brightness' CLI tool (brew install brightness). DO NOT use for getting brightness.", {"level": prop("integer", "brightness level 0-100")}, ("level",), "setting brightness", brightness_set),
    Tool("dark_mode_toggle", "USE when user asks to toggle macOS dark mode on or off. DO NOT use for focus mode (use focus_mode_set).", {}, (), "toggling dark mode", dark_mode_toggle),
    Tool("focus_mode_set", "USE when user asks to enable or disable Do Not Disturb / Focus mode. Requires 'on' argument (true/false). DO NOT use for dark mode (use dark_mode_toggle).", {"on": prop("boolean", "true or false")}, ("on",), "setting focus mode", focus_mode_set),
    Tool("media_play_pause", "USE when user asks to play or pause current media playback. Sends media key to active media app.", {}, (), "media play/pause", media_play_pause),
    Tool("media_next", "USE when user asks to skip to the next track in Music, Spotify, or other media apps.", {}, (), "media next", media_next),
    Tool("media_previous", "USE when user asks to go to the previous track in Music, Spotify, or other media apps.", {}, (), "media previous", media_previous),
    Tool("media_now_playing", "USE when user asks what song or track is currently playing. Returns running media apps (Music, Spotify).", {}, (), "media now playing", media_now_playing),
    Tool("cpu_memory_top", "USE when user asks for top processes by CPU or RAM usage. Optional 'n' (count, max 20) and 'sort' (cpu/mem) arguments. DO NOT use for disk or network info.", {"n": prop("integer", "number of processes"), "sort": prop("string", "cpu or mem")}, (), "listing top processes", cpu_memory_top),
    Tool("disk_usage_breakdown", "USE when user asks about disk space usage. Shows df -h output and largest folders in home directory. DO NOT use for CPU/memory info.", {}, (), "checking disk usage", disk_usage_breakdown),
    Tool("network_status", "USE when user asks about active network interfaces, IP addresses, or VPN/Tailscale status. DO NOT use for Wi-Fi toggling or Bluetooth.", {}, (), "checking network", network_status),
    Tool("window_tile_left", "USE when user asks to tile the front window to the left half of the screen. DO NOT use for right half, maximize, minimize, or close.", {}, (), "tiling window left", window_tile_left),
    Tool("window_tile_right", "USE when user asks to tile the front window to the right half of the screen. DO NOT use for left half, maximize, minimize, or close.", {}, (), "tiling window right", window_tile_right),
    Tool("window_maximize", "USE when user asks to maximize the front window. DO NOT use for tile, minimize, or close.", {}, (), "maximizing window", window_maximize),
    Tool("window_minimize", "USE when user asks to minimize the front window. DO NOT use for tile, maximize, or close.", {}, (), "minimizing window", window_minimize),
    Tool("window_close_active", "USE when user asks to close the front window. DO NOT use for quit entire app (use quit_app instead).", {}, (), "closing window", window_close_active, risk_level="medium"),
    Tool("git_status", "USE when user asks for git status of a repository. Optional 'repo_path' argument (defaults to current directory). DO NOT use for git log.", {"repo_path": prop("string", "repository path")}, (), "git status", git_status),
    Tool("git_log", "USE when user asks for recent git commit history. Optional 'repo_path' and 'n' (count) arguments. DO NOT use for git status.", {"repo_path": prop("string", "repository path"), "n": prop("integer", "number of commits")}, (), "git log", git_log),
    Tool("open_in_vscode", "USE when user asks to open a file or folder in Visual Studio Code. Requires 'path' argument. DO NOT use for opening URLs.", {"path": prop("string", "file or folder path")}, ("path",), "opening in VS Code", open_in_vscode),
    Tool("custom_workflow_run", "USE when user asks to run a named custom workflow from workflows.json (e.g. 'Study Mode', 'Work Mode', 'Sleep Mode'). Requires 'name' argument. Executes multiple steps sequentially.", {"name": prop("string", "workflow name")}, ("name",), "running workflow", custom_workflow_run, risk_level="medium"),
    Tool("reload_workflows", "USE when user modifies workflows.json and wants to reload without restarting the server.", {}, (), "reloading workflows", _guarded(reload_workflows)),
]
