"""Contracts for explicitly scoped macOS integrations."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

APPS = {"finder": "com.apple.finder", "notes": "com.apple.Notes", "textedit": "com.apple.TextEdit"}


class NativeError(Exception):
    def __init__(self, code: str, action: str | None = None):
        self.code, self.action = code, action
        super().__init__(code)


@dataclass(frozen=True)
class AxRef:
    ref: str
    role: str
    name: str | None = None
    value_hash: str | None = None


@dataclass(frozen=True)
class Snapshot:
    elements: tuple[AxRef, ...] = ()
    paused: bool = False


@dataclass(frozen=True)
class ActionResult:
    ok: bool
    action: str


@dataclass(frozen=True)
class Window:
    bundle: str
    pid: int
    window_id: int


class NativeBackend(Protocol):
    name: str

    def is_available(self) -> bool: ...
    def ax_snapshot(self, app: str) -> Snapshot: ...
    def ax_click(self, app: str, ref: str) -> ActionResult: ...
    def ax_type(self, app: str, ref: str, text: str) -> ActionResult: ...
    def ax_menu(self, app: str, path: list[str]) -> ActionResult: ...
    def capture_window(self, window: Window) -> bytes: ...
    def windows(self, app: str) -> tuple[Window, ...]: ...
    def app_open(self, app: str) -> ActionResult: ...
    def app_quit(self, app: str) -> ActionResult: ...
