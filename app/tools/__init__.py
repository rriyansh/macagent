from __future__ import annotations

from . import browser, fs, macapps, shell
from .base import Tool

TOOLS: dict[str, Tool] = {t.name: t for t in (*fs.TOOLS, *shell.TOOLS, *browser.TOOLS, *macapps.TOOLS)}
