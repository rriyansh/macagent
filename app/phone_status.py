"""Read-only native process status; no events, screen frames, or window text."""
from __future__ import annotations

import asyncio

_RUNNING = """
ObjC.import('AppKit');
function run(argv) {
  var processes = $.NSRunningApplication.runningApplicationsWithBundleIdentifier(argv[0]);
  return processes.count > 0 ? 'running' : 'stopped';
}
"""
_SLOTS = asyncio.Semaphore(2)


async def running(bundle: str) -> bool | None:
    if _SLOTS.locked():
        return None
    async with _SLOTS:
        try:
            proc = await asyncio.create_subprocess_exec(
                "/usr/bin/osascript", "-l", "JavaScript", "-e", _RUNNING, bundle,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            return None
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=3)
        except (TimeoutError, asyncio.CancelledError) as error:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            await proc.communicate()
            if isinstance(error, asyncio.CancelledError):
                raise
            return None
        if proc.returncode or out.strip() not in (b"running", b"stopped"):
            return None
        return out.strip() == b"running"
