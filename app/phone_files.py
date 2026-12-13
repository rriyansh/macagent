"""Read-only workspace navigation for the paired phone companion."""
from __future__ import annotations

import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException

_VISIBLE = re.compile(r"[^./\\\x00-\x1f\x7f][^/\\\x00-\x1f\x7f]{0,118}")
PREVIEW_TYPES = frozenset({".txt", ".md", ".csv", ".json", ".py", ".js", ".ts", ".css", ".yaml", ".yml"})
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK
_MAX_DEPTH = 8
_MAX_ENTRIES = 200


def visible(name: str) -> bool:
    return bool(_VISIBLE.fullmatch(name)) and name not in {".", ".."}


def components(relative: str) -> list[str]:
    parts = relative.split("/") if relative else []
    if len(parts) > _MAX_DEPTH or not all(visible(p) for p in parts):
        raise HTTPException(400, "Use a visible path inside the phone workspace.")
    return parts


@contextmanager
def open_directory(root: Path, parts: list[str]):
    """Open each path component relative to a non-followed parent descriptor."""
    fd = None
    try:
        try:
            fd = os.open(root, _DIR_FLAGS)
            for part in parts:
                child = os.open(part, _DIR_FLAGS, dir_fd=fd)
                os.close(fd)
                fd = child
        except OSError as error:
            raise HTTPException(404, "Workspace folder not available.") from error
        yield fd
    finally:
        if fd is not None:
            os.close(fd)


def list_folder(root: Path, directory: str) -> dict:
    parts = components(directory)
    entries = []
    truncated = False
    with open_directory(root, parts) as fd, os.scandir(fd) as children:
        for i, child in enumerate(children):
            if i >= 1_000 or len(entries) >= _MAX_ENTRIES:
                truncated = True
                break
            if not visible(child.name):
                continue
            try:
                info = child.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISDIR(info.st_mode) and len(parts) < _MAX_DEPTH:
                entries.append({"name": child.name, "kind": "directory", "size": None})
            elif (len(parts) < _MAX_DEPTH and stat.S_ISREG(info.st_mode)
                    and info.st_nlink == 1 and not info.st_mode & 0o111
                    and Path(child.name).suffix.lower() in PREVIEW_TYPES):
                entries.append({"name": child.name, "kind": "text", "size": info.st_size})
    entries.sort(key=lambda item: (item["kind"] != "directory", item["name"].casefold()))
    return {"directory": directory, "entries": entries, "truncated": truncated}
