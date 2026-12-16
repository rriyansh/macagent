"""Global configurable shortcut - default Control+Space."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
import json

from ..native.backend import NativeError


def enabled() -> bool:
    return os.getenv("SKYDIVE_GLOBAL_SHORTCUT", "off") == "on"


@dataclass
class ShortcutConfig:
    key: str = "Space"
    modifiers: tuple[str, ...] = ("Control",)
    action: str = "toggle_panel"

    def to_string(self) -> str:
        mods = "+".join(self.modifiers)
        return f"{mods}+{self.key}" if mods else self.key

    @classmethod
    def from_string(cls, s: str) -> "ShortcutConfig":
        parts = s.split("+")
        if len(parts) == 1:
            return cls(key=parts[0], modifiers=())
        return cls(key=parts[-1], modifiers=tuple(parts[:-1]))


DEFAULT_SHORTCUT = ShortcutConfig(key="Space", modifiers=("Control",))

CONFIG_DIR = Path.home() / ".macagent"
CONFIG_FILE = CONFIG_DIR / "global_shortcut.json"


def load_shortcut(device_id: str = "default") -> ShortcutConfig:
    if not enabled():
        return DEFAULT_SHORTCUT
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        if CONFIG_FILE.is_file():
            data = json.loads(CONFIG_FILE.read_text())
            sc = data.get(device_id)
            if sc:
                return ShortcutConfig.from_string(sc)
    except Exception:
        pass
    return DEFAULT_SHORTCUT


def save_shortcut(device_id: str, shortcut: ShortcutConfig) -> None:
    if not enabled():
        return
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        data = {}
        if CONFIG_FILE.is_file():
            data = json.loads(CONFIG_FILE.read_text())
        data[device_id] = shortcut.to_string()
        CONFIG_FILE.write_text(json.dumps(data))
    except Exception:
        pass


if __name__ == "__main__":
    sc = ShortcutConfig(key="Space", modifiers=("Control",))
    print(f"Shortcut: {sc.to_string()}")
    sc2 = ShortcutConfig.from_string("Cmd+Shift+Space")
    print(f"Parsed: {sc2.modifiers}+{sc2.key}")
