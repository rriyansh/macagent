"""Scope experimental native AX tools to local desktop approval."""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import asdict
from contextvars import ContextVar

from . import allowed_bundle, get_backend
from .backend import NativeError
from .share import read
from .. import audit
from ..tools.base import Tool, prop


NATIVE_RUN = ContextVar("native_run_id", default=None)


async def _run(method: str, args: dict, run_id: str | None = None) -> str:
    started = time.monotonic()
    backend = app = None
    ok = False
    try:
        app = allowed_bundle(args["app"])
        backend = get_backend()
        if method in {"ax_click", "ax_type", "ax_menu", "app_open", "app_quit"}:
            try:
                await asyncio.to_thread(audit.check_writable)
            except (ValueError, OSError):
                raise NativeError("native_audit_unavailable") from None
        argv = {"ax_click": (args.get("ref"),), "ax_type": (args.get("ref"), args.get("text")),
                "ax_menu": ([args.get("menu")],)}.get(method, ())
        if method == "capture_window":
            frame = await asyncio.to_thread(backend.capture_window, read(app))
            ok = True
            return json.dumps({"ok": True, "bytes": len(frame), "window": "locally approved"})
        result = await asyncio.to_thread(getattr(backend, method), app, *argv)
        ok = bool(getattr(result, "ok", True))
        return json.dumps(asdict(result))
    except NativeError as exc:
        return "ERROR: " + exc.code + (f"; {exc.action}" if exc.action else "")
    finally:
        try:
            await asyncio.to_thread(audit.record, f"native_{method}" if not method.startswith("ax_") else method,
                                    args, "low" if method == "ax_snapshot" else "high", ok,
                                    (time.monotonic()-started)*1000, "desktop", run_id=run_id,
                                    layer="screenshot" if method == "capture_window" else
                                    "ax" if method.startswith("ax_") else "os-api",
                                    native_app=app, native_backend=backend.name if backend else None)
        except (ValueError, OSError):
            if ok and method in {"ax_click", "ax_type", "ax_menu", "app_open", "app_quit"}:
                # The OS may already have applied the action. Never retry it
                # automatically or present an unaudited action as a success.
                raise NativeError("native_action_may_have_completed_audit_write_failed") from None


def _tool(name: str, method: str, description: str, kwargs: dict | None = None,
          risk: str = "high") -> Tool:
    async def run(args: dict) -> str:
        return await _run(method, args, NATIVE_RUN.get())
    properties = {"app": prop("string", "owner-allowlisted Finder, Notes or TextEdit")} | (kwargs or {})
    return Tool(name, description, properties, tuple(properties), description, run, risk_level=risk)


TOOLS = {tool.name: tool for tool in [
    _tool("ax_snapshot", "ax_snapshot", "Read bounded roles and safe UI labels. Never reads field values.", risk="low"),
    _tool("ax_click", "ax_click", "Press Finder's View menu using a fresh AX ref.", {"ref": prop("string", "snapshot ref")}),
    _tool("ax_type", "ax_type", "Insert plain text into an approved, focused TextEdit document.", {
        "ref": prop("string", "snapshot ref"), "text": prop("string", "plain text up to 280 characters")}),
    _tool("ax_menu", "ax_menu", "Open Finder's View menu only.", {"menu": prop("string", "View")}),
    _tool("native_capture_window", "capture_window", "Check capture of the window approved locally. Never saves or returns pixels to the model."),
    _tool("native_app_open", "app_open", "Open an allowed native Mac app."),
    _tool("native_app_quit", "app_quit", "Request normal termination of Notes or TextEdit."),
]}
