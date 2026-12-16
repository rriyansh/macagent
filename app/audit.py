"""Private append-only action metadata. Never records arguments or raw output."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
from datetime import datetime, timezone
from pathlib import Path

_TOOL = re.compile(r"[A-Za-z0-9_.:-]{1,140}")
_RISKS = {"low", "medium", "high", "unknown"}
_SOURCES = {"phone", "desktop"}
_MAX_BYTES = 16 * 1024 * 1024
_ACTION_ONLY = {"clipboard_pull", "clipboard_push"}


def _open(flags: int) -> int:
    folder = Path.home() / ".macagent"
    folder.mkdir(mode=0o700, exist_ok=True)
    dfd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if os.fstat(dfd).st_uid != os.getuid():
            raise PermissionError("Invalid audit directory owner")
        fd = os.open("audit.jsonl", flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=dfd)
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_mode & 0o077):
            os.close(fd)
            raise PermissionError("Invalid audit file permissions")
        return fd
    finally:
        os.close(dfd)


def check_writable() -> None:
    fd = _open(os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    try:
        if os.fstat(fd).st_size >= _MAX_BYTES:
            raise OSError("Audit log has reached its size limit")
    finally:
        os.close(fd)


def record(tool: str, args: dict, risk: str, ok: bool, duration_ms: float, source: str, *,
           run_id: str | None = None, layer: str | None = None,
           native_app: str | None = None, native_backend: str | None = None) -> None:
    # Salt each entry to prevent guessing low-entropy tool arguments.
    # The salt and serialized arguments remain in memory only.
    payload = json.dumps(args, sort_keys=True, ensure_ascii=True, default=lambda _: None).encode()
    digest = hashlib.sha256(secrets.token_bytes(32) + payload).hexdigest()
    row = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "tool": tool if _TOOL.fullmatch(tool) else "unknown",
        "args_hash": digest,
        "risk_level": risk if risk in _RISKS else "unknown",
        "result_ok": bool(ok),
        "duration_ms": round(max(0, duration_ms), 1),
        "source": source if source in _SOURCES else "unknown",
    }
    if run_id and re.fullmatch(r"[0-9a-f]{32}", run_id):
        row["run_id"] = run_id
    if layer in {"os-api", "applescript", "web", "ax", "screenshot"}:
        row["layer"] = layer
    if native_backend in {"macos", "mock"}:
        row["backend"] = native_backend
        if native_app in {"com.apple.finder", "com.apple.Notes", "com.apple.TextEdit"}:
            row["app"] = native_app
        ref = args.get("ref")
        if isinstance(ref, str) and 0 < len(ref) <= 64:
            row["ref_hash"] = hashlib.sha256(secrets.token_bytes(32) + ref.encode()).hexdigest()
    _append(row)


def record_action(tool: str, ok: bool, duration_ms: float) -> None:
    """Store action metadata only; never accept or digest transferred content."""
    if tool not in _ACTION_ONLY:
        raise ValueError("Unknown metadata-only action")
    _append({
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "tool": tool,
        "risk_level": "medium",
        "result_ok": bool(ok),
        "duration_ms": round(max(0, duration_ms), 1),
        "source": "phone",
    })


def record_preview(verb: str, stats: dict) -> None:
    """Append an exact-window preview's fixed, non-content metadata only."""
    # Keep other audit writers and record keys unchanged.
    from .native.preview import TARGETS

    bundle = stats.get("target_bundle")
    if verb not in {"start", "stop"} or not isinstance(bundle, str) or bundle not in TARGETS:
        raise ValueError("Invalid preview metadata")
    fields = {key: stats.get(key) for key in ("fps", "frames", "bytes", "duration_ms")}
    if any(type(value) is not int or value < 0 for value in fields.values()):
        raise ValueError("Invalid preview counters")
    _append({
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "tool": "desktop_preview_" + verb,
        "args_hash": hashlib.sha256(secrets.token_bytes(32)).hexdigest(),
        "risk_level": "low",
        "result_ok": True,
        "duration_ms": fields.pop("duration_ms"),
        "source": "desktop",
        "layer": "screenshot",
        "app": bundle,
        "preview": fields,
    })


def _append(row: dict) -> None:
    fd = _open(os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    try:
        if os.fstat(fd).st_size >= _MAX_BYTES:
            raise OSError("Audit log has reached its size limit")
        raw = json.dumps(row, separators=(",", ":")).encode() + b"\n"
        if os.write(fd, raw) != len(raw):
            raise OSError("Incomplete audit write")
    finally:
        os.close(fd)


def page(number: int, size: int = 50) -> tuple[list[dict], bool]:
    """Return newest first, projecting each row onto the public safe schema."""
    try:
        fd = _open(os.O_RDONLY)
    except FileNotFoundError:
        return [], False
    offset = (number - 1) * size
    selected = []
    seen = 0
    with os.fdopen(fd, "rb") as stream:
        chunks = stream.read(_MAX_BYTES + 2048).splitlines()
    for raw in reversed(chunks):
        if not (0 < len(raw) <= 1024):
            continue
        try:
            row = json.loads(raw)
            ts = datetime.fromisoformat(row["ts"])
            tool, risk, source = (row[key] for key in ("tool", "risk_level", "source"))
            digest = row.get("args_hash")
            duration, ok = row["duration_ms"], row["result_ok"]
            digest_valid = (digest is None and source == "phone") if tool in _ACTION_ONLY else (
                isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}", digest) is not None
            )
            if not (_TOOL.fullmatch(tool) and digest_valid
                    and risk in _RISKS and source in _SOURCES and type(ok) is bool
                    and type(duration) in (float, int) and 0 <= duration < 3_600_000):
                continue
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
        if seen >= offset:
            event = {"ts": ts.isoformat(), "tool": tool, "risk_level": risk,
                     "result_ok": ok, "duration_ms": duration, "source": source}
            if digest is not None:
                event["args_hash"] = digest
            selected.append(event)
            if len(selected) > size:
                return selected[:size], True
        seen += 1
    return selected, False
