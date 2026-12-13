"""Owner-enabled, one-shot plain text transfers through the native Mac clipboard."""
from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Awaitable, Callable


MAX_BYTES = 10 * 1024
TIMEOUT_SECONDS = 3
_EXECUTABLES = {
    "pull": ("/usr/bin/pbpaste", "-Prefer", "txt"),
    "push": ("/usr/bin/pbcopy",),
}
# Do not forward private application settings or credentials to child processes.
_ENV = {"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8"}


class InvalidText(ValueError):
    pass


class TextTooLarge(ValueError):
    pass


class ClientDisconnected(Exception):
    pass


def enabled() -> bool:
    return sys.platform == "darwin" and os.getenv("PHONE_CLIPBOARD_ENABLED", "").strip().lower() == "true"


def _plain(text: str) -> str:
    if any((ord(ch) < 32 and ch not in "\t\n\r") or 127 <= ord(ch) <= 159 for ch in text):
        raise InvalidText()
    return text


def text_bytes(text: str) -> bytes:
    try:
        value = _plain(text).encode("utf-8", errors="strict")
    except UnicodeError as error:
        raise InvalidText() from error
    if len(value) > MAX_BYTES:
        raise TextTooLarge()
    return value


async def _native(direction: str, value: bytes = b"") -> str:
    clipboard = await asyncio.create_subprocess_exec(
        *_EXECUTABLES[direction], stdin=asyncio.subprocess.PIPE if direction == "push" else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE if direction == "pull" else asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL, env=_ENV, limit=MAX_BYTES + 1,
    )
    try:
        if direction == "push":
            await clipboard.communicate(input=value)
            if clipboard.returncode:
                raise OSError("Native clipboard transfer failed")
            return ""
        assert clipboard.stdout is not None
        try:
            # Only read one byte beyond the bound, then kill before further output can accumulate.
            await clipboard.stdout.readexactly(MAX_BYTES + 1)
        except asyncio.IncompleteReadError as error:
            raw = error.partial
        else:
            raise TextTooLarge()
        if await clipboard.wait():
            raise OSError("Native clipboard transfer failed")
        try:
            # pbpaste may fall back to formatted PostScript/RTF despite -Prefer txt.
            if raw.lstrip().startswith((b"{\\rtf", b"%!PS-Adobe")):
                raise InvalidText()
            return _plain(raw.decode("utf-8", errors="strict"))
        except UnicodeError as error:
            raise InvalidText() from error
    finally:
        if clipboard.returncode is None:
            try:
                clipboard.kill()
            except ProcessLookupError:
                pass
        # Reap bounded residual output from the killed fixed utility.
        if clipboard.returncode is None or direction == "pull":
            try:
                await asyncio.wait_for(clipboard.communicate(), timeout=0.5)
            except (TimeoutError, OSError, RuntimeError):
                pass


async def transfer(direction: str, disconnected: Callable[[], Awaitable[bool]], value: bytes = b"") -> str:
    async def watch() -> None:
        while not await disconnected():
            await asyncio.sleep(0.075)

    if await disconnected():
        raise ClientDisconnected()
    task = asyncio.create_task(_native(direction, value))
    watcher = asyncio.create_task(watch())
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            done, _ = await asyncio.wait((task, watcher), return_when=asyncio.FIRST_COMPLETED)
            if task in done:
                return task.result()
            watcher.result()
            raise ClientDisconnected()
    finally:
        task.cancel()
        watcher.cancel()
        await asyncio.gather(task, watcher, return_exceptions=True)
