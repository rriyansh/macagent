"""Usage meter - local counter of session seconds and actions, soft pause at %."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path
import json

from ..native.backend import NativeError


def enabled() -> bool:
    return os.getenv("SKYDIVE_USAGE_METER", "off") == "on"


@dataclass
class UsageConfig:
    limit_seconds: int = 3600  # 1 hour default
    limit_actions: int = 100
    soft_pause_percent: int = 80  # Pause at 80%
    notice_thresholds: tuple[int, ...] = (10, 25, 50, 75, 90)


@dataclass
class UsageState:
    session_seconds: int = 0
    session_actions: int = 0
    total_seconds: int = 0
    total_actions: int = 0
    last_notice_percent: int = 0
    paused: bool = False
    session_start: float = field(default_factory=time.monotonic)


DEFAULT_CONFIG = UsageConfig()

CONFIG_DIR = Path.home() / ".macagent"
CONFIG_FILE = CONFIG_DIR / "usage_meter.json"


class UsageMeter:
    def __init__(self, session_id: str, config: UsageConfig | None = None,
                 clock=None):
        self.session_id = session_id
        self.config = config or DEFAULT_CONFIG
        self._clock = clock or time.monotonic
        self.state = UsageState(session_start=self._clock())

    def record_action(self) -> list[int]:
        """Record an action, return list of notice thresholds crossed."""
        self.state.session_actions += 1
        return self._check_notices()

    def update_time(self) -> list[int]:
        """Update session time, return list of notice thresholds crossed."""
        now = self._clock()
        self.state.session_seconds = int(now - self.state.session_start)
        return self._check_notices()

    def _check_notices(self) -> list[int]:
        if self.config.limit_seconds <= 0 and self.config.limit_actions <= 0:
            return []
        
        time_pct = (self.state.session_seconds / self.config.limit_seconds * 100) if self.config.limit_seconds > 0 else 0
        action_pct = (self.state.session_actions / self.config.limit_actions * 100) if self.config.limit_actions > 0 else 0
        current_pct = max(time_pct, action_pct)
        
        notices = []
        for threshold in self.config.notice_thresholds:
            if self.state.last_notice_percent < threshold <= current_pct:
                notices.append(threshold)
        
        if notices:
            self.state.last_notice_percent = max(notices)
        
        # Check soft pause
        if current_pct >= self.config.soft_pause_percent and not self.state.paused:
            self.state.paused = True
        
        return notices

    def is_paused(self) -> bool:
        return self.state.paused

    def get_usage_percent(self) -> float:
        time_pct = (self.state.session_seconds / self.config.limit_seconds * 100) if self.config.limit_seconds > 0 else 0
        action_pct = (self.state.session_actions / self.config.limit_actions * 100) if self.config.limit_actions > 0 else 0
        return max(time_pct, action_pct)

    def reset_session(self) -> None:
        self.state = UsageState(session_start=self._clock())

    def to_dict(self) -> dict:
        return {
            "session_seconds": self.state.session_seconds,
            "session_actions": self.state.session_actions,
            "total_seconds": self.state.total_seconds,
            "total_actions": self.state.total_actions,
            "usage_percent": self.get_usage_percent(),
            "paused": self.state.paused,
        }


# Registry
_meters: dict[str, UsageMeter] = {}


def get_usage_meter(session_id: str, config: UsageConfig | None = None) -> UsageMeter:
    if session_id not in _meters:
        _meters[session_id] = UsageMeter(session_id, config)
    return _meters[session_id]


def remove_usage_meter(session_id: str) -> None:
    _meters.pop(session_id, None)


if __name__ == "__main__":
    meter = UsageMeter("test", UsageConfig(limit_seconds=10, limit_actions=5))
    print(f"Initial: {meter.to_dict()}")
    for i in range(6):
        meter.record_action()
        print(f"After action {i+1}: {meter.to_dict()}")
        if meter.is_paused():
            print("PAUSED!")
            break
