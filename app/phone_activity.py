"""Private, bounded app-launch history. No chat, clipboard, or token data."""
from __future__ import annotations

import json
import os
import re
import stat
import threading
from datetime import datetime, timezone
from pathlib import Path

_LOCK = threading.Lock()
_LIMIT = 256 * 1024
_LINE = 1024
_BUNDLE = re.compile(r"[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)+")
_RESULTS = {"opened", "denied", "unavailable", "timed_out", "cancelled", "failed"}


def _directory() -> int:
    path = Path.home() / ".macagent"
    path.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    if os.fstat(fd).st_uid != os.getuid():
        os.close(fd)
        raise PermissionError("Invalid activity directory owner")
    return fd


def _open(directory: int, name: str, flags: int) -> int:
    fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=directory)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or info.st_mode & 0o077:
        os.close(fd)
        raise PermissionError("Invalid activity file")
    return fd


def log_launch(bundle: str | None, result: str, duration_ms: float) -> None:
    if result not in _RESULTS:
        raise ValueError("Unknown activity result")
    safe_bundle = bundle if bundle and len(bundle) <= 140 and _BUNDLE.fullmatch(bundle) else None
    row = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tool": "app_open",
        "args": {"bundle": safe_bundle} if safe_bundle and result != "denied" else {},
        "result": result,
        "duration_ms": max(0, round(duration_ms, 1)),
    }
    raw = (json.dumps(row, separators=(",", ":")) + "\n").encode()
    with _LOCK:
        directory = _directory()
        try:
            fd = _open(directory, "history.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND)
            if os.fstat(fd).st_size + len(raw) > _LIMIT:
                os.close(fd)
                os.replace("history.jsonl", "history.previous.jsonl", src_dir_fd=directory, dst_dir_fd=directory)
                fd = _open(directory, "history.jsonl", os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            with os.fdopen(fd, "ab") as out:
                out.write(raw)
        finally:
            os.close(directory)


def recent() -> list[dict]:
    with _LOCK:
        try:
            directory = _directory()
        except FileNotFoundError:
            return []
        rows = []
        try:
            for name in ("history.previous.jsonl", "history.jsonl"):
                try:
                    fd = _open(directory, name, os.O_RDONLY)
                except FileNotFoundError:
                    continue
                with os.fdopen(fd, "rb") as stream:
                    for raw in stream.read(_LIMIT).splitlines():
                        if not raw or len(raw) > _LINE:
                            continue
                        try:
                            row = json.loads(raw)
                        except (UnicodeDecodeError, ValueError):
                            continue
                        if (not isinstance(row, dict) or row.get("tool") != "app_open"
                                or not isinstance(row.get("result"), str) or row["result"] not in _RESULTS):
                            continue
                        args = row.get("args")
                        bundle = args.get("bundle") if isinstance(args, dict) else None
                        raw_ts, duration = row.get("ts"), row.get("duration_ms")
                        if not isinstance(raw_ts, str) or len(raw_ts) > 32 or type(duration) not in (int, float):
                            continue
                        try:
                            when = datetime.fromisoformat(raw_ts)
                        except ValueError:
                            continue
                        if not 0 <= duration < 60_000:
                            continue
                        rows.append({
                            "ts": when.isoformat(), "tool": "app_open", "result": row["result"],
                            "args": {"bundle": bundle} if isinstance(bundle, str) and len(bundle) <= 140 and _BUNDLE.fullmatch(bundle) else {},
                            "duration_ms": duration,
                        })
        finally:
            os.close(directory)
    return rows[-50:][::-1]
