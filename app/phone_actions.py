"""Fixed native menu actions. A request can never supply a script or text."""
from __future__ import annotations

import asyncio
import json
import sys
import time
from functools import lru_cache

from .config import ROOT

_SLOTS = asyncio.Semaphore(1)


@lru_cache(maxsize=1)
def manifest() -> dict:
    return json.loads((ROOT / "app_controls.json").read_text(encoding="utf-8"))


def actions(bundle: str) -> list[dict]:
    return [{"id": row["id"], "label": row["label"]} for row in manifest().get(bundle, ())]


async def run(bundle: str, action_id: str) -> dict:
    start = time.monotonic()

    def outcome(ok: bool, error: str = "") -> dict:
        return {"ok": ok, "stdout": "", "stderr": error, "duration_ms": round((time.monotonic() - start) * 1000, 1)}

    selected = next((row for row in manifest().get(bundle, ()) if row["id"] == action_id), None)
    if selected is None:
        return outcome(False, "Action not supported for this app.")
    if sys.platform != "darwin":
        return outcome(False, "Native menu actions require macOS.")
    if _SLOTS.locked():
        return outcome(False, "Another app action is running.")
    async with _SLOTS:
        try:
            process = await asyncio.create_subprocess_exec(
                "/usr/bin/osascript", "-e", selected["applescript"],
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            return outcome(False, "macOS automation unavailable.")
        try:
            code = await asyncio.wait_for(process.wait(), 5)
        except (TimeoutError, asyncio.CancelledError) as error:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            await process.wait()
            if isinstance(error, asyncio.CancelledError):
                raise
            return outcome(False, "macOS did not complete the action in time.")
        if code:
            return outcome(False, "macOS denied the action or the menu item was not available.")
        return outcome(True)
