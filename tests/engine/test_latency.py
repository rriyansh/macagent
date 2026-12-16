"""Tests for latency measurement."""
import asyncio
import time
import unittest
from unittest.mock import patch

from app.engine.latency import (
    LatencyTracker, LatencyRegistry, LatencySample,
    enabled, save_samples, load_samples, get_latency_summary
)


class LatencyTrackerTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_LATENCY": "on"}))
        LatencyRegistry._trackers.clear()

    def test_tracker_creation(self):
        tracker = LatencyTracker("session-1")
        self.assertEqual(tracker.session_id, "session-1")
        self.assertEqual(tracker.get_samples(), [])

    def test_mark_first_frame(self):
        tracker = LatencyTracker("session-1")
        tracker.set_backend("skydive")
        tracker.set_provider("local")
        tracker.mark_first_frame(50.0)
        tracker.mark_frame()
        tracker.record_sample()
        sample = tracker.get_latest()
        self.assertIsNotNone(sample)
        self.assertEqual(sample.first_frame_latency_ms, 50.0)
        self.assertEqual(sample.total_frames, 1)
        self.assertEqual(sample.backend, "skydive")
        self.assertEqual(sample.provider, "local")

    def test_mark_first_action(self):
        tracker = LatencyTracker("session-1")
        tracker.set_backend("skydive")
        tracker.set_provider("local")
        tracker.mark_first_frame(50.0)
        tracker.mark_frame()
        tracker.mark_first_action(800.0)
        tracker.mark_action()
        tracker.record_sample()
        sample = tracker.get_latest()
        self.assertEqual(sample.first_action_latency_ms, 800.0)
        self.assertEqual(sample.total_actions, 1)

    def test_frame_drops(self):
        tracker = LatencyTracker("session-1")
        tracker.mark_first_frame(50.0)
        tracker.mark_frame()
        tracker.mark_frame(dropped=True)
        tracker.mark_frame()
        tracker.mark_frame(dropped=True)
        tracker.record_sample()
        sample = tracker.get_latest()
        self.assertEqual(sample.frame_drops, 2)
        self.assertEqual(sample.total_frames, 4)

    def test_action_to_frame_gap(self):
        tracker = LatencyTracker("session-1")
        tracker.mark_first_frame(50.0)
        tracker.mark_frame()
        tracker.mark_action()
        # Small delay to ensure measurable gap
        import time
        time.sleep(0.01)
        tracker.mark_frame()
        tracker.record_sample()
        sample = tracker.get_latest()
        self.assertIsNotNone(sample.action_to_next_frame_ms)
        self.assertGreater(sample.action_to_next_frame_ms, 0)

    def test_max_samples_limit(self):
        tracker = LatencyTracker("session-1")
        for i in range(150):
            tracker.mark_first_frame(float(i))
            tracker.mark_frame()
            tracker.record_sample()
        self.assertEqual(len(tracker.get_samples()), 100)

    def test_clear(self):
        tracker = LatencyTracker("session-1")
        tracker.mark_first_frame(50.0)
        tracker.mark_frame()
        tracker.record_sample()
        tracker.clear()
        self.assertEqual(tracker.get_samples(), [])

    def test_registry_get_or_create(self):
        tracker1 = LatencyRegistry.get("session-1")
        tracker2 = LatencyRegistry.get("session-1")
        self.assertIs(tracker1, tracker2)

    def test_registry_remove(self):
        LatencyRegistry.get("session-1")
        LatencyRegistry.remove("session-1")
        tracker = LatencyRegistry.get("session-1")
        self.assertEqual(tracker.get_samples(), [])

    def test_get_all_samples(self):
        tracker1 = LatencyRegistry.get("session-1")
        tracker1.mark_first_frame(50.0)
        tracker1.mark_frame()
        tracker1.record_sample()

        tracker2 = LatencyRegistry.get("session-2")
        tracker2.mark_first_frame(60.0)
        tracker2.mark_frame()
        tracker2.record_sample()

        all_samples = LatencyRegistry.get_all_samples()
        self.assertEqual(len(all_samples), 2)


class LatencyDisabledTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_LATENCY": "off"}))

    def test_enabled_false(self):
        self.assertFalse(enabled())


class LatencyPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_LATENCY": "on"}))
        LatencyRegistry._trackers.clear()

    def test_save_and_load_samples(self):
        import os
        from pathlib import Path
        # Clear existing file
        latency_dir = Path.home() / ".macagent" / "latency"
        latency_file = latency_dir / "latency.jsonl"
        if latency_file.is_file():
            latency_file.unlink()

        tracker = LatencyTracker("session-1")
        tracker.set_backend("skydive")
        tracker.set_provider("local")
        tracker.mark_first_frame(50.0)
        tracker.mark_frame()
        tracker.mark_first_action(800.0)
        tracker.mark_action()
        tracker.record_sample()

        save_samples(tracker.get_samples())
        loaded = load_samples(100)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].first_frame_latency_ms, 50.0)
        self.assertEqual(loaded[0].first_action_latency_ms, 800.0)

    def test_get_latency_summary(self):
        import os
        from pathlib import Path
        # Clear existing file
        latency_dir = Path.home() / ".macagent" / "latency"
        latency_file = latency_dir / "latency.jsonl"
        if latency_file.is_file():
            latency_file.unlink()

        tracker = LatencyTracker("session-1")
        tracker.set_backend("skydive")
        tracker.set_provider("local")
        tracker.mark_first_frame(50.0)
        tracker.mark_frame()
        tracker.mark_first_action(800.0)
        tracker.mark_action()
        tracker.record_sample()

        LatencyRegistry._trackers["session-1"] = tracker
        summary = get_latency_summary()
        self.assertEqual(summary["samples"], 1)
        self.assertEqual(summary["first_frame_latency_avg_ms"], 50.0)
        self.assertEqual(summary["first_action_latency_avg_ms"], 800.0)

    def test_summary_with_no_frames_does_not_divide_by_zero(self):
        tracker = LatencyRegistry.get("session-1")
        tracker.record_sample()  # total_frames == 0
        summary = get_latency_summary()
        self.assertEqual(summary["samples"], 1)
        self.assertIsNone(summary["frame_drop_rate"])
        self.assertIsNone(summary["target_met"])

    def test_action_gap_needs_a_frame_after_the_action(self):
        tracker = LatencyTracker("session-1")
        tracker.mark_frame()
        tracker.mark_action()
        sample = tracker.record_sample()
        # No frame has arrived after the action yet, so there is no
        # action-to-next-frame gap to report (the old code reported
        # the reverse frame-to-action interval instead).
        self.assertIsNone(sample.action_to_next_frame_ms)

    def test_get_latency_summary_empty(self):
        import os
        from pathlib import Path
        # Clear existing file
        latency_dir = Path.home() / ".macagent" / "latency"
        latency_file = latency_dir / "latency.jsonl"
        if latency_file.is_file():
            latency_file.unlink()

        LatencyRegistry._trackers.clear()
        summary = get_latency_summary()
        self.assertEqual(summary["samples"], 0)
        self.assertIsNone(summary["first_frame_latency_avg_ms"])


class LatencySampleTests(unittest.TestCase):
    def test_sample_creation(self):
        sample = LatencySample(
            timestamp=time.time(),
            session_id="test",
            first_frame_latency_ms=50.0,
            first_action_latency_ms=800.0,
            frame_drops=2,
            action_to_next_frame_ms=10.0,
            total_frames=10,
            total_actions=5,
            backend="skydive",
            provider="local",
        )
        self.assertEqual(sample.session_id, "test")
        self.assertEqual(sample.first_frame_latency_ms, 50.0)
        self.assertEqual(sample.frame_drops, 2)


if __name__ == "__main__":
    import time
    unittest.main()
