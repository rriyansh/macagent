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


class GlobalShortcutListener:
    """Registers the configured shortcut (default Control+Space) to start
    the session. pynput GlobalHotKeys when available; injectable factory
    for mocked tests. Registration actually starts the listener."""

    def __init__(self, on_start, config: ShortcutConfig | None = None,
                 listener_factory=None):
        self.on_start = on_start
        self.config = config or load_shortcut()
        self._factory = listener_factory
        self._listener = None
        self.start_calls = 0

    def hotkey_string(self) -> str:
        mods = "+".join(f"<{m.lower()}>" for m in self.config.modifiers)
        key = self.config.key.lower()
        key = f"<{key}>" if len(key) > 1 else key
        return f"{mods}+{key}" if mods else key

    def _fire(self) -> None:
        self.start_calls += 1
        self.on_start()

    def start(self):
        hotkeys = {self.hotkey_string(): self._fire}
        if self._factory is not None:
            self._listener = self._factory(hotkeys)
        else:
            from pynput import keyboard  # optional; macOS Input Monitoring
            self._listener = keyboard.GlobalHotKeys(hotkeys)
        self._listener.start()
        return self._listener

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
