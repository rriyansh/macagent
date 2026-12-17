"""Model speed tiers - Default and Fastest."""
from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import json


def enabled() -> bool:
    return os.getenv("SKYDIVE_MODEL_SPEED", "off") == "on"


class ModelTier(str, Enum):
    DEFAULT = "default"
    FASTEST = "fastest"


@dataclass
class ModelTierConfig:
    provider_timeout_s: int
    max_tokens: int
    temperature: float
    num_predict: int


TIERS = {
    ModelTier.DEFAULT: ModelTierConfig(
        provider_timeout_s=60,
        max_tokens=2048,
        temperature=0.0,
        num_predict=768,
    ),
    ModelTier.FASTEST: ModelTierConfig(
        provider_timeout_s=15,
        max_tokens=512,
        temperature=0.0,
        num_predict=256,
    ),
}

DEFAULT_TIER = ModelTier.DEFAULT

CONFIG_DIR = Path.home() / ".macagent"
CONFIG_FILE = CONFIG_DIR / "model_tier.json"


def load_tier(device_id: str = "default") -> ModelTier:
    if not enabled():
        return DEFAULT_TIER
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        if CONFIG_FILE.is_file():
            data = json.loads(CONFIG_FILE.read_text())
            return ModelTier(data.get(device_id, DEFAULT_TIER.value))
    except Exception:
        pass
    return DEFAULT_TIER


def save_tier(device_id: str, tier: ModelTier) -> None:
    if not enabled():
        return
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        data = {}
        if CONFIG_FILE.is_file():
            data = json.loads(CONFIG_FILE.read_text())
        data[device_id] = tier.value
        CONFIG_FILE.write_text(json.dumps(data))
    except Exception:
        pass


def get_tier_config(tier: ModelTier | None = None, device_id: str = "default") -> ModelTierConfig:
    if tier is None:
        tier = load_tier(device_id)
    return TIERS.get(tier, TIERS[DEFAULT_TIER])


if __name__ == "__main__":
    print("Tiers:")
    for t, c in TIERS.items():
        print(f"  {t.value}: {c}")

# Smallest completion budget the provider accepts for a chat completion.
MIN_MAX_TOKENS = 16


def apply_tier_to_request(base_timeout_s: float, base_max_tokens: int,
                          tier: ModelTier | None = None,
                          device_id: str = "default") -> dict:
    """Map the selected tier onto a provider request (S9 wiring).

    Default keeps the caller's timeout/max_tokens and reasoning budget.
    Fastest halves the timeout, drops max_tokens to the provider minimum
    and disables the reasoning token budget.
    """
    if tier is None:
        tier = load_tier(device_id)
    if tier is ModelTier.FASTEST:
        return {"timeout_s": base_timeout_s / 2,
                "max_tokens": MIN_MAX_TOKENS,
                "reasoning_enabled": False}
    return {"timeout_s": base_timeout_s,
            "max_tokens": base_max_tokens,
            "reasoning_enabled": True}
