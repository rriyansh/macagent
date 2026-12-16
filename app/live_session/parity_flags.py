"""Observe the opt-in parity flags without performing any native operation."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import os


@dataclass(frozen=True)
class ParityFlags:
    engine: str = "off"
    preview: bool = False
    capture: bool = False
    overlay: bool = False
    voice: bool = False
    input: bool = False
    takeover: bool = False
    usage_meter: bool = False

    @classmethod
    def read(cls, values: Mapping[str, str] | None = None) -> ParityFlags:
        config = os.environ if values is None else values
        engine = config.get("SKYDIVE_ENGINE", "off")
        return cls(
            engine if engine in {"off", "dry_run", "live"} else "off",
            config.get("SKYDIVE_PREVIEW") == "on",
            config.get("SKYDIVE_LIVE_CAPTURE") == "on",
            config.get("SKYDIVE_OVERLAY") == "on",
            config.get("SKYDIVE_VOICE") == "on",
            config.get("SKYDIVE_INPUT") == "on",
            config.get("SKYDIVE_TAKEOVER") == "on",
            config.get("SKYDIVE_USAGE_METER") == "on",
        )
