from __future__ import annotations

import asyncio
import json
import os
import secrets
import shutil
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

from .config import ROOT, settings
from .run_control import CURRENT_DESKTOP_RUN, DesktopRun

PENDING_TTL = 600
_SYSTEM_DENY = (
    "/System", "/Library", "/usr", "/bin", "/sbin", "/etc", "/var", "/private",
    "/Applications", "/Volumes", "/cores", "/opt", "/dev",
)

# System-critical processes that must never be quit or forced by the agent.
APP_QUIT_DENY = frozenset({
    "loginwindow", "Dock", "Finder", "SystemUIServer", "WindowServer",
    "kernel_task", "launchd", "spindump", "sysdiagnose",
})


def is_protected_app(name: str) -> bool:
    return name.strip().lower() in {n.lower() for n in APP_QUIT_DENY}


# --- Audit log ---
AUDIT_LOG_DIR = Path.home() / ".macagent"
AUDIT_LOG_PATH = AUDIT_LOG_DIR / "audit.log"
AUDIT_LOG_MAX_MB = 10


def _audit_rotate() -> None:
    try:
        if AUDIT_LOG_PATH.is_file() and AUDIT_LOG_PATH.stat().st_size > AUDIT_LOG_MAX_MB * 1024 * 1024:
            AUDIT_LOG_PATH.rename(AUDIT_LOG_DIR / "audit.log.1")
    except Exception:
        pass


def audit_log(tool: str, input: dict, risk_level: str, approved_by: str | None, result: str, duration_ms: float) -> None:
    """Append a JSON line to the audit log, never recording clipboard payloads."""
    if tool.casefold().startswith(("clipboard_", "pbcopy", "pbpaste")):
        input = {}
        result = "[clipboard content omitted]"
    try:
        _audit_rotate()
        AUDIT_LOG_DIR.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "tool": tool,
            "input": input,
            "risk_level": risk_level,
            "approved_by": approved_by,
            "result": result[:200],
            "duration_ms": round(duration_ms, 1),
        }
        with AUDIT_LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception:
        pass


# --- Destructive action backup ---
BACKUP_DIR = AUDIT_LOG_DIR / "backups"


def backup_file(path: Path) -> Path | None:
    """Copy a file to the backup directory before destructive operations."""
    try:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        ts = int(time.time() * 1000)
        dest = BACKUP_DIR / f"{ts}_{path.name}"
        if path.is_dir():
            shutil.copytree(path, dest)
        else:
            shutil.copy2(path, dest)
        return dest
    except Exception:
        return None


class ToolError(Exception):
    """Expected, model-readable failure."""


def _deny_roots() -> list[Path]:
    home = Path.home()
    user = [
        home / "Library", home / ".ssh", home / ".gnupg", home / ".aws", home / ".config",
        home / ".kube", home / ".docker", home / ".zsh_history", home / ".bash_history",
        home / ".zshrc", home / ".zprofile", home / ".bash_profile",
        ROOT, settings.brave_profile,
    ]
    return [Path(p).resolve() for p in (*_SYSTEM_DENY, *user)]


def _within(path: Path, root: Path) -> bool:
    p, r = str(path).casefold(), str(root).casefold().rstrip("/")
    return p == r or p.startswith(r + "/")


def resolve_safe(raw: str, write: bool = False) -> Path:
    if not raw or "\x00" in raw:
        raise ToolError("invalid path")
    p = Path(os.path.expanduser(raw))
    if not p.is_absolute():
        p = settings.workspace / p
    p = p.resolve()
    for deny in _deny_roots():
        if _within(p, deny):
            raise ToolError(f"path is protected: {p}")
    roots = [settings.workspace] if write else [settings.workspace, *settings.read_roots]
    # Allow only the actual resolved path components. Keep case-insensitive
    # matching for *denials* so alternate casing cannot evade protected roots.
    if not any(p.is_relative_to(root.resolve()) for root in roots):
        allowed = ", ".join(str(r) for r in roots)
        raise ToolError(f"path outside allowed folders ({allowed})")
    return p


def rel(p: Path) -> str:
    try:
        return str(p.relative_to(settings.workspace)) or "."
    except ValueError:
        return str(p)


@dataclass
class Pending:
    id: str
    description: str
    action: Callable[[], str | Awaitable[str]]
    created: float
    asynchronous: bool = False
    desktop_run: DesktopRun | None = None


PENDING: dict[str, Pending] = {}


def queue_confirmation(description: str, action: Callable[[], str | Awaitable[str]], *, asynchronous: bool = False) -> str:
    desktop_run = CURRENT_DESKTOP_RUN.get()
    if desktop_run is not None and desktop_run.stop.is_set():
        raise ToolError("Task stopped; no approval was created.")
    now = time.time()
    for k in [k for k, v in PENDING.copy().items() if now - v.created > PENDING_TTL]:
        PENDING.pop(k, None)
    if len(PENDING) >= 128:
        raise ToolError("Too many pending approvals; review them before trying again")
    pid = secrets.token_hex(16)
    PENDING[pid] = Pending(pid, description, action, now, asynchronous, desktop_run)
    return f"CONFIRMATION_REQUIRED:{pid}:{description}"


def invalidate_run_reviews(run: DesktopRun) -> None:
    for pid, item in PENDING.copy().items():
        if item.desktop_run is run:
            PENDING.pop(pid, None)


async def resolve_confirmation(pid: str, approve: bool) -> str:
    item = PENDING.pop(pid, None)
    if item is None or time.time() - item.created > PENDING_TTL:
        return "This request expired or was already handled."
    if item.desktop_run is not None and item.desktop_run.stop.is_set():
        return "Task stopped; this request cannot run."
    if not approve:
        return f"Cancelled: {item.description}"
    try:
        if item.asynchronous:
            return await item.action()
        return await asyncio.to_thread(item.action)
    except Exception as exc:
        return f"Failed: {type(exc).__name__}: {exc}"


def deletion_identity(p: Path) -> tuple[int, ...]:
    if resolve_safe(str(p), write=True) != p:
        raise ToolError("delete target changed; review it again")
    try:
        st = p.lstat()
    except OSError:
        raise ToolError("delete target changed; review it again") from None
    if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
        raise ToolError("only ordinary files and folders can be deleted")
    return st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def delete_target(p: Path, expected: tuple[int, ...] | None = None) -> str:
    if expected is not None and deletion_identity(p) != expected:
        raise ToolError("delete target changed; review it again")
    if backup_file(p) is None:
        raise ToolError("backup failed; nothing was deleted")
    if expected is not None and deletion_identity(p) != expected:
        raise ToolError("delete target changed; review it again")
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p)
    else:
        p.unlink()
    return f"Deleted {rel(p)}"
