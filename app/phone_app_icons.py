"""Serve only bounded PNG previews from discovered, revalidated Mac app bundles."""
from __future__ import annotations

import os
import re
import stat
import struct
import subprocess
import tempfile
import time
import zlib
from collections import OrderedDict
from pathlib import Path
from threading import BoundedSemaphore, Lock

from .phone_app_catalog import AppLocation, app_location, bundle_metadata, open_bundle

MAX_ICNS = 8 * 1024 * 1024
MAX_PNG = 128 * 1024
ICON_SIZE = 128
ICON_TTL_SECONDS = 24 * 60 * 60
MAX_CACHE = 64
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE_FLAGS = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
_ICON_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._@+-]{0,118}\.icns", re.IGNORECASE)
_PNG = b"\x89PNG\r\n\x1a\n"
_CACHE_LOCK = Lock()
_SIPS_SLOTS = BoundedSemaphore(2)
_cache: OrderedDict[tuple[str, AppLocation], tuple[float, bytes]] = OrderedDict()


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack("!I", len(data)) + kind + data + struct.pack("!I", zlib.crc32(kind + data))


def _placeholder() -> bytes:
    shade = b"\x61\x47\x8b"
    light = b"\xe0\xcb\xff"
    rows = bytearray()
    for y in range(32):
        rows.append(0)
        for x in range(32):
            rows.extend(light if 8 <= x < 24 and 8 <= y < 24 and (x in (8, 23) or y in (8, 23)) else shade)
    return _PNG + _png_chunk(b"IHDR", struct.pack("!IIBBBBB", 32, 32, 8, 2, 0, 0, 0)) + _png_chunk(
        b"IDAT", zlib.compress(rows)
    ) + _png_chunk(b"IEND", b"")


PLACEHOLDER_PNG = _placeholder()


def valid_png(data: bytes) -> bool:
    if not data.startswith(_PNG) or not 45 <= len(data) <= MAX_PNG:
        return False
    position = len(_PNG)
    has_pixels = False
    while position + 12 <= len(data):
        length = struct.unpack_from("!I", data, position)[0]
        end = position + 12 + length
        if end > len(data):
            return False
        kind = data[position + 4:position + 8]
        raw = data[position + 8:end - 4]
        if zlib.crc32(kind + raw) != struct.unpack_from("!I", data, end - 4)[0]:
            return False
        if position == len(_PNG):
            if kind != b"IHDR" or length != 13:
                return False
            width, height = struct.unpack_from("!II", raw)
            if not (1 <= width <= ICON_SIZE and 1 <= height <= ICON_SIZE):
                return False
        if kind == b"IDAT" and length:
            has_pixels = True
        if kind == b"IEND":
            return length == 0 and has_pixels and end == len(data)
        position = end
    return False


def _icon_files(metadata: dict):
    # Some apps only describe their icon in the primary-icon dictionary.
    # Keep the same restricted filename policy for every candidate.
    candidates = [metadata.get("CFBundleIconFile"), metadata.get("CFBundleIconName")]
    declared = metadata.get("CFBundleIcons")
    if isinstance(declared, dict):
        primary = declared.get("CFBundlePrimaryIcon")
        if isinstance(primary, dict):
            candidates.extend((primary.get("CFBundleIconFile"), primary.get("CFBundleIconName")))
            files = primary.get("CFBundleIconFiles")
            if isinstance(files, list):
                candidates.extend(files[:16])
    candidates.append("AppIcon.icns")
    found = set()
    for candidate in candidates:
        if not isinstance(candidate, str) or not 1 <= len(candidate) <= 124:
            continue
        if candidate.lower().endswith((".png", ".jpg", ".jpeg", ".pdf", ".heic")):
            continue
        if not candidate.lower().endswith(".icns"):
            candidate += ".icns"
        if _ICON_NAME.fullmatch(candidate) and candidate not in found:
            found.add(candidate)
            yield candidate


def _read_icns(bundle: str, location: AppLocation) -> bytes | None:
    try:
        bundle_fd = open_bundle(location)
        try:
            metadata = bundle_metadata(bundle_fd)
            if metadata is None or metadata.get("CFBundleIdentifier") != bundle:
                return None
            contents_fd = os.open("Contents", _DIR_FLAGS, dir_fd=bundle_fd)
            try:
                resources_fd = os.open("Resources", _DIR_FLAGS, dir_fd=contents_fd)
                try:
                    for name in _icon_files(metadata):
                        try:
                            fd = os.open(name, _FILE_FLAGS, dir_fd=resources_fd)
                            with os.fdopen(fd, "rb") as source:
                                st = os.fstat(source.fileno())
                                if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or not 8 <= st.st_size <= MAX_ICNS:
                                    continue
                                raw = source.read(MAX_ICNS + 1)
                            if len(raw) <= MAX_ICNS and raw[:4] == b"icns" and int.from_bytes(raw[4:8], "big") == len(raw):
                                return raw
                        except OSError:
                            continue
                finally:
                    os.close(resources_fd)
            finally:
                os.close(contents_fd)
        finally:
            os.close(bundle_fd)
    except (OSError, ValueError):
        pass
    return None


def _convert_icns(raw: bytes) -> bytes | None:
    try:
        with tempfile.TemporaryDirectory(prefix="macagent-icon-") as folder:
            source, output = Path(folder) / "input.icns", Path(folder) / "output.png"
            source.write_bytes(raw)
            proc = subprocess.run(
                ["/usr/bin/sips", "-s", "format", "png", "--resampleHeightWidthMax",
                 str(ICON_SIZE), str(source), "--out", str(output)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=3, check=False, shell=False,
            )
            if proc.returncode != 0:
                return None
            with output.open("rb") as stream:
                data = stream.read(MAX_PNG + 1)
            return data if valid_png(data) else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def phone_app_icon(bundle: str) -> bytes:
    location = app_location(bundle)
    if location is None:
        return PLACEHOLDER_PNG
    key = bundle, location
    with _CACHE_LOCK:
        cached = _cache.get(key)
        if cached is not None and time.monotonic() - cached[0] < ICON_TTL_SECONDS:
            _cache.move_to_end(key)
            return cached[1]
        _cache.pop(key, None)
    if not _SIPS_SLOTS.acquire(blocking=False):
        return PLACEHOLDER_PNG
    try:
        raw = _read_icns(bundle, location)
        converted = _convert_icns(raw) if raw is not None else None
    finally:
        _SIPS_SLOTS.release()
    if converted is None:
        return PLACEHOLDER_PNG
    with _CACHE_LOCK:
        _cache[key] = time.monotonic(), converted
        _cache.move_to_end(key)
        while len(_cache) > MAX_CACHE:
            _cache.popitem(last=False)
    return converted
