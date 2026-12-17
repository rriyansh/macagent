"""Latency measurement for live capture and action pipelines.

Tracks: first-frame latency, first-action latency, frame drops, action-to-next-frame gap.
Persists last 100 samples per session. Target: first action after first frame < 1s on local provider.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from dataclasses import dataclass, asdict
from pathlib import Path


MAX_SAMPLES = 100
LATENCY_DIR = Path.home() / ".macagent" / "latency"


@dataclass(frozen=True)
class LatencySample:
    timestamp: float
    session_id: str
    first_frame_latency_ms: float | None = None
    first_action_latency_ms: float | None = None
    frame_drops: int = 0
    action_to_next_frame_ms: float | None = None
    total_frames: int = 0
    total_actions: int = 0
    backend: str = "unknown"
    provider: str = "unknown"


class LatencyTracker:
    def __init__(self, session_id: str, clock=None):
        self.session_id = session_id
        self._clock = clock or time.monotonic
        self._lock = threading.RLock()
        self._samples: deque[LatencySample] = deque(maxlen=MAX_SAMPLES)
        self._first_frame_time: float | None = None
        self._first_action_time: float | None = None
        self._last_frame_time: float | None = None
        self._last_action_time: float | None = None
        self._frame_count = 0
        self._action_count = 0
        self._frame_drops = 0
        self._session_start = self._clock()
        self._backend = "unknown"
        self._provider = "unknown"
        self._first_frame_latency: float | None = None
        self._first_action_latency: float | None = None
        self._last_action_to_frame_gap: float | None = None
        self._awaiting_frame_after_action = False

    def set_backend(self, backend: str) -> None:
        with self._lock:
            self._backend = backend

    def set_provider(self, provider: str) -> None:
        with self._lock:
            self._provider = provider

    def mark_first_frame(self, latency_ms: float | None = None) -> None:
        with self._lock:
            if self._first_frame_time is None:
                self._first_frame_time = self._clock()
                # Store the latency from session start to first frame
                self._first_frame_latency = (latency_ms if latency_ms is not None else (self._first_frame_time - self._session_start) * 1000)

    def mark_frame(self, dropped: bool = False) -> None:
        with self._lock:
            self._frame_count += 1
            if dropped:
                self._frame_drops += 1
            now = self._clock()
            if self._awaiting_frame_after_action and self._last_action_time is not None:
                # Action-to-next-frame: first frame arriving after an action.
                self._last_action_to_frame_gap = now - self._last_action_time
                self._awaiting_frame_after_action = False
            self._last_frame_time = now

    def mark_first_action(self, latency_ms: float | None = None) -> None:
        with self._lock:
            if self._first_action_time is None:
                self._first_action_time = self._clock()
                self._first_action_latency = (latency_ms if latency_ms is not None else (self._first_action_time - self._session_start) * 1000)

    def mark_action(self) -> None:
        with self._lock:
            self._action_count += 1
            self._last_action_time = self._clock()
            self._awaiting_frame_after_action = True

    def record_sample(self) -> LatencySample:
        with self._lock:
            sample = LatencySample(
                timestamp=time.time(),
                session_id=self.session_id,
                first_frame_latency_ms=self._first_frame_latency,
                first_action_latency_ms=self._first_action_latency,
                frame_drops=self._frame_drops,
                action_to_next_frame_ms=(self._last_action_to_frame_gap * 1000
                                         if self._last_action_to_frame_gap is not None else None),
                total_frames=self._frame_count,
                total_actions=self._action_count,
                backend=self._backend,
                provider=self._provider,
            )
            self._samples.append(sample)
            return sample

    def get_samples(self) -> list[LatencySample]:
        with self._lock:
            return list(self._samples)

    def get_latest(self) -> LatencySample | None:
        with self._lock:
            return self._samples[-1] if self._samples else None

    def clear(self) -> None:
        with self._lock:
            self._samples.clear()


class LatencyRegistry:
    _trackers: dict[str, LatencyTracker] = {}
    _lock = threading.RLock()

    @classmethod
    def get(cls, session_id: str) -> LatencyTracker:
        with cls._lock:
            if session_id not in cls._trackers:
                cls._trackers[session_id] = LatencyTracker(session_id)
            return cls._trackers[session_id]

    @classmethod
    def remove(cls, session_id: str) -> None:
        with cls._lock:
            cls._trackers.pop(session_id, None)

    @classmethod
    def get_all_samples(cls) -> list[LatencySample]:
        with cls._lock:
            all_samples = []
            for tracker in cls._trackers.values():
                all_samples.extend(tracker.get_samples())
            return sorted(all_samples, key=lambda s: s.timestamp)[-MAX_SAMPLES:]


def enabled() -> bool:
    return os.getenv("SKYDIVE_LATENCY", "off") == "on"


def save_samples(samples: list[LatencySample], path=None) -> None:
    if not enabled():
        return
    path = path or (LATENCY_DIR / "latency.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("a") as f:
            for sample in samples:
                f.write(json.dumps(asdict(sample)) + "\n")
    except OSError:
        pass


def load_samples(limit: int = MAX_SAMPLES, path=None) -> list[LatencySample]:
    if not enabled():
        return []
    path = path or (LATENCY_DIR / "latency.jsonl")
    if not path.is_file():
        return []
    try:
        with path.open() as f:
            lines = f.readlines()[-limit:]
        samples = []
        for line in lines:
            data = json.loads(line)
            samples.append(LatencySample(**data))
        return samples
    except (OSError, ValueError, TypeError):
        return []


def get_latency_summary() -> dict:
    samples = LatencyRegistry.get_all_samples()
    if not samples:
        return {
            "samples": 0,
            "first_frame_latency_avg_ms": None,
            "first_action_latency_avg_ms": None,
            "frame_drop_rate": None,
            "action_to_frame_gap_avg_ms": None,
            "target_met": None,
        }

    valid_first_frame = [s.first_frame_latency_ms for s in samples if s.first_frame_latency_ms is not None]
    valid_first_action = [s.first_action_latency_ms for s in samples if s.first_action_latency_ms is not None]
    valid_gaps = [s.action_to_next_frame_ms for s in samples if s.action_to_next_frame_ms is not None]

    # Target: first action after first frame under 1s. Pair the two
    # latencies within each sample; zipping independently-filtered
    # lists pairs values from different sessions.
    paired = [(s.first_frame_latency_ms, s.first_action_latency_ms) for s in samples
              if s.first_frame_latency_ms is not None
              and s.first_action_latency_ms is not None]
    target_met = (sum(1 for frame, action in paired if frame + action < 1000) / len(paired)
                  if paired else None)
    total_frames = sum(s.total_frames for s in samples)

    return {
        "samples": len(samples),
        "first_frame_latency_avg_ms": sum(valid_first_frame) / len(valid_first_frame) if valid_first_frame else None,
        "first_action_latency_avg_ms": sum(valid_first_action) / len(valid_first_action) if valid_first_action else None,
        "frame_drop_rate": (sum(s.frame_drops for s in samples) / total_frames
                            if total_frames else None),
        "action_to_frame_gap_avg_ms": sum(valid_gaps) / len(valid_gaps) if valid_gaps else None,
        "target_met": target_met,
    }


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "summary":
        print(json.dumps(get_latency_summary(), indent=2))
    else:
        tracker = LatencyTracker("test")
        tracker.set_backend("skydive")
        tracker.set_provider("local")
        time.sleep(0.01)
        tracker.mark_first_frame(50.0)
        tracker.mark_frame()
        tracker.mark_frame()
        tracker.mark_first_action(800.0)
        tracker.mark_action()
        tracker.record_sample()
        print(json.dumps(asdict(tracker.get_latest()), indent=2))
