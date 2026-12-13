"""The paired phone's explicit, owner-configured macOS Shortcuts actions."""
from __future__ import annotations

import asyncio
import hashlib
import os
import stat
import sys
from pathlib import Path

EXECUTABLE = Path("/usr/bin/shortcuts")
TIMEOUT = 30
MAX_SHORTCUTS = 32
MAX_NAME = 120
MAX_CONFIG = MAX_SHORTCUTS * (MAX_NAME + 1)


class ShortcutUnavailable(RuntimeError):
    pass


def allowed() -> dict[str, str]:
    raw = os.getenv("SHORTCUTS_ALLOW", "")
    if not raw or len(raw) > MAX_CONFIG or not raw.isprintable():
        return {}
    names = [name.strip() for name in raw.split(",")]
    if len(names) > MAX_SHORTCUTS or any(
        not name or len(name) > MAX_NAME or name.startswith("-") or not name.isprintable()
        for name in names
    ):
        return {}
    catalog = {hashlib.sha256(name.encode("utf-8")).hexdigest()[:32]: name for name in names}
    if len(catalog) != len(set(names)):
        return {}
    return catalog


def available() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        info = EXECUTABLE.lstat()
    except OSError:
        return False
    return (
        stat.S_ISREG(info.st_mode) and info.st_uid == 0
        and not (info.st_mode & 0o022) and os.access(EXECUTABLE, os.X_OK)
    )


async def _kill(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    try:
        await asyncio.wait_for(proc.wait(), timeout=1)
    except TimeoutError:
        # The asyncio subprocess transport still owns reaping the child.
        pass


async def run(name: str) -> bool:
    if name not in allowed().values() or not available():
        raise ShortcutUnavailable
    try:
        proc = await asyncio.create_subprocess_exec(
            str(EXECUTABLE), "run", name,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home()), "LANG": "en_US.UTF-8"},
        )
    except OSError:
        raise ShortcutUnavailable from None
    try:
        return await asyncio.wait_for(proc.wait(), timeout=TIMEOUT) == 0
    except (TimeoutError, asyncio.CancelledError):
        await _kill(proc)
        raise
