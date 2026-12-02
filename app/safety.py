from __future__ import annotations

import asyncio
import os
import secrets
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import ROOT, settings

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
    if not any(_within(p, r) for r in roots):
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
    action: Callable[[], str]
    created: float


PENDING: dict[str, Pending] = {}


def queue_confirmation(description: str, action: Callable[[], str]) -> str:
    now = time.time()
    for k in [k for k, v in PENDING.items() if now - v.created > PENDING_TTL]:
        del PENDING[k]
    pid = secrets.token_hex(4)
    PENDING[pid] = Pending(pid, description, action, now)
    return f"CONFIRMATION_REQUIRED:{pid}:{description}"


async def resolve_confirmation(pid: str, approve: bool) -> str:
    item = PENDING.pop(pid, None)
    if item is None:
        return "This request expired or was already handled."
    if not approve:
        return f"Cancelled: {item.description}"
    try:
        return await asyncio.to_thread(item.action)
    except Exception as exc:
        return f"Failed: {type(exc).__name__}: {exc}"


def delete_target(p: Path) -> str:
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p)
    else:
        p.unlink()
    return f"Deleted {rel(p)}"
