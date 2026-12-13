"""A finite phone control surface; no tool registry or client-supplied command."""
from __future__ import annotations

import asyncio
import re


_SCRIPT = "/usr/bin/osascript"
_ACTIONS: dict[str, tuple[str, tuple[str, ...], bool]] = {
    "volume-up": ("Volume +", (_SCRIPT, "-e", """set n to (output volume of (get volume settings)) + 5
if n > 100 then set n to 100
set volume output volume n
return n"""), False),
    "volume-down": ("Volume −", (_SCRIPT, "-e", """set n to (output volume of (get volume settings)) - 5
if n < 0 then set n to 0
set volume output volume n
return n"""), False),
    "mute": ("Toggle mute", (_SCRIPT, "-e", """set wasMuted to output muted of (get volume settings)
set volume output muted (not wasMuted)
return not wasMuted"""), False),
    "dark-mode": ("Dark Mode", (_SCRIPT, "-e", 'tell application "System Events" to tell appearance preferences to set dark mode to not dark mode'), False),
    "sleep": ("Sleep Mac", ("/usr/bin/pmset", "sleepnow"), True),
    "battery": ("Battery", ("/usr/bin/pmset", "-g", "batt"), False),
    "now-playing": ("Now Playing", (_SCRIPT, "-e", """if application "Music" is running then
    tell application "Music"
        if player state is playing then return (name of current track) & " — " & (artist of current track)
    end tell
end if
return "Nothing playing in Music"
"""), False),
}
_SLOTS = asyncio.Semaphore(1)


def definitions() -> list[dict]:
    return [{"id": key, "label": value[0], "confirmation": value[2]} for key, value in _ACTIONS.items()]


async def _run(argv: tuple[str, ...]) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(5):
            data = await proc.stdout.read(4097)
            if len(data) > 4096:
                raise ValueError("Output exceeded the display limit.")
            code = await proc.wait()
    except BaseException:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.wait()
        raise
    return code, data.decode(errors="replace").strip()


async def run(action: str) -> tuple[bool, str]:
    if _SLOTS.locked():
        return False, "Another quick action is running."
    async with _SLOTS:
        try:
            code, out = await _run(_ACTIONS[action][1])
        except (TimeoutError, OSError, ValueError):
            return False, "The Mac did not complete that action."
    if code:
        return False, "The Mac declined that action or it is unavailable."
    if action in {"volume-up", "volume-down"} and out.isdigit():
        return True, f"Volume: {max(0, min(100, int(out)))}%"
    if action == "battery":
        level = re.search(r"\b(\d{1,3})%", out)
        return True, f"Battery: {level[1]}%" if level else "Battery level unavailable."
    if action == "now-playing":
        safe = "".join(c for c in out if c.isprintable())[:320]
        return True, safe or "Nothing playing in Music."
    if action == "mute":
        return True, "Muted." if out.lower() == "true" else "Unmuted."
    return True, "Action accepted by the Mac."
