"""Custom instructions - per-user text field injected into planner."""
from __future__ import annotations

import os
from pathlib import Path
import json

from ..native.backend import NativeError


def enabled() -> bool:
    return os.getenv("SKYDIVE_CUSTOM_INSTRUCTIONS", "off") == "on"


CONFIG_DIR = Path.home() / ".macagent"
CONFIG_FILE = CONFIG_DIR / "custom_instructions.json"


def load_instructions(user_id: str = "default") -> str:
    if not enabled():
        return ""
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        if CONFIG_FILE.is_file():
            data = json.loads(CONFIG_FILE.read_text())
            return data.get(user_id, "")
    except Exception:
        pass
    return ""


def save_instructions(user_id: str, instructions: str) -> None:
    if not enabled():
        return
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        data = {}
        if CONFIG_FILE.is_file():
            data = json.loads(CONFIG_FILE.read_text())
        data[user_id] = instructions
        CONFIG_FILE.write_text(json.dumps(data))
    except Exception:
        pass


def inject_into_system_prompt(base_prompt: str, user_id: str = "default") -> str:
    instructions = load_instructions(user_id)
    if not instructions:
        return base_prompt
    return base_prompt + f"\n\nCUSTOM INSTRUCTIONS:\n{instructions}"


if __name__ == "__main__":
    save_instructions("default", "Always use dark mode. Prefer concise answers.")
    print(f"Loaded: {load_instructions('default')}")
    base = "You are a helpful assistant."
    print(f"Injected: {inject_into_system_prompt(base)}")
