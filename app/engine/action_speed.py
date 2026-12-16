"""Action speed profiles - Deliberate, Balanced, Fast."""
from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import json


def enabled() -> bool:
    return os.getenv("SKYDIVE_ACTION_SPEED", "off") == "on"


class SpeedProfile(str, Enum):
    DELIBERATE = "deliberate"
    BALANCED = "balanced"
    FAST = "fast"


@dataclass
class ActionSpeedConfig:
    mouse_move_duration_ms: int
    typing_delay_ms: int
    wait_between_actions_ms: int
    click_delay_ms: int
    scroll_delay_ms: int


PROFILES = {
    SpeedProfile.DELIBERATE: ActionSpeedConfig(
        mouse_move_duration_ms=1000,
        typing_delay_ms=100,
        wait_between_actions_ms=500,
        click_delay_ms=200,
        scroll_delay_ms=300,
    ),
    SpeedProfile.BALANCED: ActionSpeedConfig(
        mouse_move_duration_ms=500,
        typing_delay_ms=50,
        wait_between_actions_ms=200,
        click_delay_ms=100,
        scroll_delay_ms=150,
    ),
    SpeedProfile.FAST: ActionSpeedConfig(
        mouse_move_duration_ms=100,
        typing_delay_ms=10,
        wait_between_actions_ms=50,
        click_delay_ms=50,
        scroll_delay_ms=50,
    ),
}

DEFAULT_PROFILE = SpeedProfile.BALANCED

CONFIG_DIR = Path.home() / ".macagent"
CONFIG_FILE = CONFIG_DIR / "action_speed.json"


def load_profile(device_id: str = "default") -> SpeedProfile:
    if not enabled():
        return DEFAULT_PROFILE
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        if CONFIG_FILE.is_file():
            data = json.loads(CONFIG_FILE.read_text())
            return SpeedProfile(data.get(device_id, DEFAULT_PROFILE.value))
    except Exception:
        pass
    return DEFAULT_PROFILE


def save_profile(device_id: str, profile: SpeedProfile) -> None:
    if not enabled():
        return
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        data = {}
        if CONFIG_FILE.is_file():
            data = json.loads(CONFIG_FILE.read_text())
        data[device_id] = profile.value
        CONFIG_FILE.write_text(json.dumps(data))
    except Exception:
        pass


def get_config(profile: SpeedProfile | None = None, device_id: str = "default") -> ActionSpeedConfig:
    if profile is None:
        profile = load_profile(device_id)
    return PROFILES.get(profile, PROFILES[DEFAULT_PROFILE])


if __name__ == "__main__":
    print("Profiles:")
    for p, c in PROFILES.items():
        print(f"  {p.value}: {c}")
