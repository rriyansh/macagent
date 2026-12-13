"""Read bounded, non-sensitive app metadata for the phone companion."""
from __future__ import annotations

import os
import plistlib
import re
import stat
import sys
import time
import unicodedata
from pathlib import Path
from threading import Lock
from xml.parsers.expat import ExpatError

BUNDLE = re.compile(r"[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)+")
MAX_ENTRIES = 4096
MAX_APPS = 384
MAX_DEPTH = 3
MAX_PLIST = 256 * 1024
CACHE_SECONDS = 60
REFRESH_SECONDS = 15
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE_FLAGS = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
_CACHE_LOCK = Lock()
_cache: tuple[float, tuple[tuple[str, str], ...], bool] | None = None


def _app_info(parent: int, folder: str) -> tuple[str, str] | None:
    try:
        bundle_fd = os.open(folder, _DIR_FLAGS, dir_fd=parent)
        try:
            contents_fd = os.open("Contents", _DIR_FLAGS, dir_fd=bundle_fd)
            try:
                fd = os.open("Info.plist", _FILE_FLAGS, dir_fd=contents_fd)
                with os.fdopen(fd, "rb") as stream:
                    st = os.fstat(stream.fileno())
                    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or not 0 < st.st_size <= MAX_PLIST:
                        return None
                    raw = stream.read(MAX_PLIST + 1)
            finally:
                os.close(contents_fd)
        finally:
            os.close(bundle_fd)
        if len(raw) > MAX_PLIST or b"<!ENTITY" in raw.upper():
            return None
        data = plistlib.loads(raw)
    except (OSError, ValueError, TypeError, OverflowError, UnicodeError, RecursionError, ExpatError, plistlib.InvalidFileException):
        return None
    if not isinstance(data, dict):
        return None
    item = data.get("CFBundleIdentifier")
    if not isinstance(item, str) or len(item) > 140 or not BUNDLE.fullmatch(item):
        return None
    label = data.get("CFBundleDisplayName") or data.get("CFBundleName")
    if not isinstance(label, str):
        label = folder[:-4]
    label = "".join(c for c in label[:160] if not unicodedata.category(c).startswith("C")).strip()
    return item, label or item


def scan_app_roots(roots: tuple[Path, ...]) -> tuple[tuple[tuple[str, str], ...], bool]:
    """Inspect fixed roots supplied by the caller, not by a browser request."""
    visited = 0
    found: dict[str, str] = {}
    truncated = False

    def walk(fd: int, depth: int) -> None:
        nonlocal visited, truncated
        try:
            with os.scandir(fd) as entries:
                for entry in entries:
                    if visited >= MAX_ENTRIES or len(found) >= MAX_APPS:
                        truncated = True
                        return
                    visited += 1
                    try:
                        if entry.name.startswith(".") or not entry.is_dir(follow_symlinks=False):
                            continue
                        if entry.name.lower().endswith(".app"):
                            app = _app_info(fd, entry.name)
                            if app:
                                found.setdefault(*app)
                            continue
                        if depth >= MAX_DEPTH:
                            continue
                        child = os.open(entry.name, _DIR_FLAGS, dir_fd=fd)
                        try:
                            walk(child, depth + 1)
                        finally:
                            os.close(child)
                    except OSError:
                        continue
        except OSError:
            pass

    for root in roots:
        try:
            fd = os.open(root, _DIR_FLAGS)
        except OSError:
            continue
        try:
            walk(fd, 0)
        finally:
            os.close(fd)
        if truncated:
            break
    return tuple(sorted(found.items(), key=lambda app: (app[1].casefold(), app[0]))), truncated


def local_app_catalog(refresh: bool = False) -> tuple[tuple[tuple[str, str], ...], bool, bool]:
    if sys.platform != "darwin":
        return (), False, False
    global _cache
    with _CACHE_LOCK:
        now = time.monotonic()
        if _cache is not None and now - _cache[0] < (REFRESH_SECONDS if refresh else CACHE_SECONDS):
            return _cache[1], _cache[2], True
        apps, truncated = scan_app_roots((Path("/Applications"), Path.home() / "Applications", Path("/System/Applications")))
        _cache = (time.monotonic(), apps, truncated)
        return apps, truncated, False
