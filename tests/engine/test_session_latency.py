"""S22 wiring: mocked capture loop populates + persists metrics."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.engine import latency
from app.engine.session_controller import SessionController


class LatencyWiringTests(unittest.IsolatedAsyncioTestCase):
    async def test_metrics_populated_and_persisted(self):
        now = [0.0]
        async def dispatch(action, args):
            return "done"
        controller = SessionController("s22", dispatch, clock=lambda: now[0])
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"SKYDIVE_LATENCY": "on"}):
            now[0] = 0.1
            controller.on_frame()            # first frame at 100ms
            now[0] = 0.2
            controller.on_frame(dropped=True)
            now[0] = 0.5
            await controller.dispatch_action("mouse_click", {})  # first action
            now[0] = 0.65
            controller.on_frame()            # action->next-frame = 150ms
            path = Path(tmp) / "latency.jsonl"
            sample = controller.persist_latency(path)
            loaded = latency.load_samples(path=path)
        self.assertAlmostEqual(sample.first_frame_latency_ms, 100.0)
        self.assertAlmostEqual(sample.first_action_latency_ms, 500.0)
        self.assertEqual(sample.frame_drops, 1)
        self.assertAlmostEqual(sample.action_to_next_frame_ms, 150.0)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].session_id, "s22")


if __name__ == "__main__":
    unittest.main()
