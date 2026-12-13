"""Locally approve one window for a short, read-only preview."""
from __future__ import annotations

import json
import os
import stat
import re
import secrets
import sys
import tempfile
import time
from pathlib import Path
from dataclasses import dataclass

from . import allowed_bundle, get_backend
from .backend import NativeError, Window

NAME = "native-window-lease.json"
LEASE_SECONDS = 45


@dataclass(frozen=True)
class Lease:
    window: Window
    generation: str


def _folder() -> Path:
    folder = Path.home() / ".macagent"
    folder.mkdir(mode=0o700, exist_ok=True)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise NativeError("native_private_directory_required")
    return folder


def create(window: Window) -> None:
    folder = _folder()
    with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as file:
        temp = Path(file.name)
        try:
            json.dump({"bundle": window.bundle, "pid": window.pid, "window": window.window_id,
                       "expires": time.time() + LEASE_SECONDS, "generation": secrets.token_hex(16)}, file)
            file.flush()
            os.replace(temp, folder / NAME)
        finally:
            temp.unlink(missing_ok=True)


def read_lease(app: str) -> Lease:
    try:
        fd = os.open(_folder() / NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
                raise NativeError("native_window_not_approved")
            raw = json.loads(file.read(2048))
        if (not isinstance(raw, dict) or raw.get("bundle") != app
            or not isinstance(raw.get("generation"), str)
            or not re.fullmatch(r"[a-f0-9]{32}", raw["generation"])
            or type(raw.get("expires")) not in {int, float}
            or not 0 < raw["expires"] - time.time() <= LEASE_SECONDS
            or any(type(raw.get(key)) is not int or raw[key] <= 0 for key in ("pid", "window"))):
            raise NativeError("native_window_not_approved")
        return Lease(Window(app, raw["pid"], raw["window"]), raw["generation"])
    except (OSError, ValueError, TypeError) as exc:
        raise NativeError("native_window_not_approved") from exc


def read(app: str) -> Window:
    return read_lease(app).window


def revoke() -> None:
    (_folder() / NAME).unlink(missing_ok=True)


def main() -> int:
    if not sys.stdin.isatty():
        print("Run this from a local Mac terminal.", file=sys.stderr)
        return 1
    if len(sys.argv) != 2:
        print("Use: python -m app.native.share Finder  (or 'stop')", file=sys.stderr)
        return 1
    try:
        if sys.argv[1] == "stop":
            revoke()
            print("Window lease ended.")
            return 0
        app = allowed_bundle(sys.argv[1])
        backend = get_backend()
        windows = backend.windows(app)
        if len(windows) != 1:
            raise NativeError("native_select_single_window")
        target = windows[0]
        print(f"Share the single visible {app} window (ID {target.window_id}) for {LEASE_SECONDS} seconds.")
        print("Close other windows and ensure this one contains no private material. No phone input is enabled.")
        if input("Type SHARE to confirm locally: ") != "SHARE":
            print("Cancelled.")
            return 1
        if backend.windows(app) != windows:
            raise NativeError("native_window_changed")
        create(target)
        print("Window approved. Bring it to the foreground and open Live App View on your phone.")
        return 0
    except NativeError as exc:
        print(exc.code + (f": {exc.action}" if exc.action else ""), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
