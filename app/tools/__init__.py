"""Desktop tool registry, built lazily.

Importing ``app.tools.base`` (as the native input layer does) must not
drag in the browser/filesystem/app tools and, through them, the whole
desktop configuration. The registry and submodules load on first use.
"""
from __future__ import annotations

from typing import Any

from .base import Tool

__all__ = ["TOOLS", "Tool", "browser", "fs", "macapps", "shell"]


def __getattr__(name: str) -> Any:
    if name == "TOOLS":
        from . import browser, fs, macapps, shell

        tools: dict[str, Tool] = {
            t.name: t for t in (*fs.TOOLS, *shell.TOOLS, *browser.TOOLS, *macapps.TOOLS)
        }
        globals()["TOOLS"] = tools
        return tools
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(__all__)
