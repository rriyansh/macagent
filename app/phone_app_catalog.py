"""Read bounded, non-sensitive app metadata for the phone companion."""
from __future__ import annotations

import os
import plistlib
import re
import selectors
import subprocess
import stat
import sys
import time
import unicodedata
from dataclasses import dataclass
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
SPOTLIGHT_QUERY = "kMDItemContentType == 'com.apple.application-bundle'"
MAX_SPOTLIGHT_BYTES = 256 * 1024
MAX_SPOTLIGHT_PATHS = 512
MAX_SPOTLIGHT_DEPTH = 10
SPOTLIGHT_SECONDS = 2
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE_FLAGS = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
_CACHE_LOCK = Lock()
_cache: tuple[float, tuple[tuple[str, str], ...], bool] | None = None


@dataclass(frozen=True)
class AppLocation:
    root: Path
    parts: tuple[str, ...]


_locations: dict[str, AppLocation] = {}


def roots() -> tuple[Path, ...]:
    return Path("/Applications"), Path.home() / "Applications", Path("/System/Applications")


def bundle_metadata(bundle_fd: int) -> dict | None:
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
        if len(raw) > MAX_PLIST or b"<!ENTITY" in raw.upper():
            return None
        data = plistlib.loads(raw)
    except (OSError, ValueError, TypeError, OverflowError, UnicodeError, RecursionError, ExpatError, plistlib.InvalidFileException):
        return None
    return data if isinstance(data, dict) else None


def open_bundle(location: AppLocation) -> int:
    """Open a discovered bundle component by component, never following symlinks."""
    if not location.parts or len(location.parts) > MAX_SPOTLIGHT_DEPTH:
        raise ValueError("Unsupported bundle depth")
    if any(not part or part.startswith(".") or "/" in part or "\x00" in part for part in location.parts):
        raise ValueError("Invalid bundle component")
    fd = os.open(location.root, _DIR_FLAGS)
    try:
        for part in location.parts:
            next_fd = os.open(part, _DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = next_fd
    except BaseException:
        os.close(fd)
        raise
    return fd


def _label(data: dict | None, folder: str) -> tuple[str, str] | None:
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


def scan_app_roots(roots: tuple[Path, ...], locations: dict[str, AppLocation] | None = None) -> tuple[tuple[tuple[str, str], ...], bool]:
    """Inspect fixed roots supplied by the caller, not by a browser request."""
    visited = 0
    found: dict[str, str] = {}
    truncated = False

    def walk(fd: int, root: Path, parts: tuple[str, ...]) -> None:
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
                            bundle_fd = os.open(entry.name, _DIR_FLAGS, dir_fd=fd)
                            try:
                                app = _label(bundle_metadata(bundle_fd), entry.name)
                            finally:
                                os.close(bundle_fd)
                            if app and app[0] not in found:
                                found[app[0]] = app[1]
                                if locations is not None:
                                    locations[app[0]] = AppLocation(root, (*parts, entry.name))
                            continue
                        if len(parts) >= MAX_DEPTH:
                            continue
                        child = os.open(entry.name, _DIR_FLAGS, dir_fd=fd)
                        try:
                            walk(child, root, (*parts, entry.name))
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
            walk(fd, root, ())
        finally:
            os.close(fd)
        if truncated:
            break
    return tuple(sorted(found.items(), key=lambda app: (app[1].casefold(), app[0]))), truncated


def _spotlight_output() -> bytes:
    """Read only bounded bytes from Apple's fixed app-bundle Spotlight query."""
    try:
        proc = subprocess.Popen(
            ["/usr/bin/mdfind", "-0", SPOTLIGHT_QUERY],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, shell=False,
        )
    except OSError:
        return b""
    output = bytearray()
    deadline = time.monotonic() + SPOTLIGHT_SECONDS
    try:
        assert proc.stdout is not None
        with selectors.DefaultSelector() as selector:
            selector.register(proc.stdout, selectors.EVENT_READ)
            while len(output) < MAX_SPOTLIGHT_BYTES:
                left = deadline - time.monotonic()
                if left <= 0 or not selector.select(left):
                    break
                chunk = os.read(proc.stdout.fileno(), min(8192, MAX_SPOTLIGHT_BYTES - len(output)))
                if not chunk:
                    break
                output.extend(chunk)
    except OSError:
        return b""
    finally:
        if proc.poll() is None:
            try:
                proc.kill()
                proc.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if proc.stdout is not None:
            proc.stdout.close()
    return bytes(output)


def _spotlight_apps(data: bytes, allowed_roots: tuple[Path, ...]):
    # Ignore the final record unless the complete NUL terminator was read.
    for raw in data.split(b"\0")[:-1][:MAX_SPOTLIGHT_PATHS]:
        if not raw or len(raw) > 4096:
            continue
        path = Path(os.fsdecode(raw))
        for root in allowed_roots:
            if not path.is_absolute() or not path.is_relative_to(root):
                continue
            parts = path.relative_to(root).parts
            # Never descend into an app bundle to discover its private helper apps.
            if not parts or not parts[-1].lower().endswith(".app") or any(
                part.lower().endswith(".app") for part in parts[:-1]
            ):
                break
            location = AppLocation(root, parts)
            try:
                fd = open_bundle(location)
                try:
                    metadata = bundle_metadata(fd)
                finally:
                    os.close(fd)
            except (OSError, ValueError):
                break
            item = _label(metadata, parts[-1])
            if item:
                yield item, location
            break


def local_app_catalog(refresh: bool = False) -> tuple[tuple[tuple[str, str], ...], bool, bool]:
    if sys.platform != "darwin":
        return (), False, False
    global _cache, _locations
    with _CACHE_LOCK:
        now = time.monotonic()
        if _cache is not None and now - _cache[0] < (REFRESH_SECONDS if refresh else CACHE_SECONDS):
            return _cache[1], _cache[2], True
        allowed_roots = roots()
        locations: dict[str, AppLocation] = {}
        apps, truncated = scan_app_roots(allowed_roots, locations)
        found = dict(apps)
        if len(found) < MAX_APPS:
            for (bundle, name), location in _spotlight_apps(_spotlight_output(), allowed_roots):
                if bundle in found:
                    continue
                if len(found) >= MAX_APPS:
                    truncated = True
                    break
                found[bundle], locations[bundle] = name, location
        apps = tuple(sorted(found.items(), key=lambda app: (app[1].casefold(), app[0])))
        _cache = (time.monotonic(), apps, truncated)
        _locations = locations
        return apps, truncated, False


def app_location(bundle: str) -> AppLocation | None:
    if len(bundle) > 140 or not BUNDLE.fullmatch(bundle):
        return None
    local_app_catalog()
    with _CACHE_LOCK:
        return _locations.get(bundle)
