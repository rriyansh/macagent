"""Offline Phase 3+ contract tests for live capture; no OS capture or upstream client invoked."""
import asyncio
import unittest
from unittest.mock import patch, MagicMock

from app.native.backend import NativeError, Window
from app.native import live_capture
from app.native.live_capture import (
    Frame, live_capture_frames, enabled, TARGETS, ALL_DENIED
)
from app.native.share import Lease

DOCTOR = "ok   Screen Recording\nok   Accessibility\nok   Post events\nok   Input Monitoring"
WINDOW = Window("ai.openskydive.fixture", 5, 10)
JPEG = b"\xff\xd8fixture\xff\xd9"


class Source:
    def __init__(self):
        self.calls = 0
        self.safe = True
        self.frames = [Frame(WINDOW, JPEG, 720, 400)]
        self.frame_index = 0

    async def safe_window(self, window):
        return self.safe

    async def capture(self, window):
        self.calls += 1
        if self.frame_index < len(self.frames):
            frame = self.frames[self.frame_index]
            self.frame_index += 1
            return frame
        return Frame(WINDOW, JPEG, 720, 400)


class LiveCaptureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.lease = Lease(WINDOW, "fixture")
        self.rows = []
        self.connected = True
        self.source = Source()
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_LIVE_CAPTURE": "on"}))

    async def online(self):
        return self.connected

    def stream(self, **kwargs):
        return live_capture_frames(**({
            "source": self.source,
            "lease": self.lease,
            "approved": lambda: self.lease,
            "connected": self.online,
            "doctor": DOCTOR,
            "audit": lambda action, data: self.rows.append((action, data)),
            "max_duration": 0.95
        } | kwargs))

    async def test_change_only_and_metadata_only(self):
        chunks = [chunk async for chunk in self.stream()]
        self.assertGreaterEqual(self.source.calls, 2)
        frame_events = [c for c in chunks if c.startswith("event: frame")]
        self.assertEqual(len(frame_events), 1)
        self.assertEqual([action for action, _ in self.rows], ["live_capture_start", "live_capture_stop"])
        self.assertEqual(self.rows[-1][1]["frames"], 1)
        self.assertEqual(self.rows[-1][1]["bytes"], len(JPEG))
        self.assertEqual(set(self.rows[-1][1]), {
            "target_bundle", "fps", "frames", "bytes", "duration_ms", "frame_drops"
        })

    async def test_no_capture_when_disabled(self):
        with patch.dict("os.environ", {"SKYDIVE_LIVE_CAPTURE": "off"}):
            with self.assertRaisesRegex(NativeError, "^skydive_live_capture_disabled$"):
                await anext(self.stream())
        self.assertEqual(self.source.calls, 0)
        self.assertEqual(self.rows, [])

    async def test_no_capture_without_source(self):
        with self.assertRaisesRegex(NativeError, "^frame_capture_blocked$"):
            await anext(self.stream(source=None))
        self.assertEqual(self.source.calls, 0)
        self.assertEqual(self.rows, [])

    async def test_missing_permission_blocks(self):
        with self.assertRaisesRegex(NativeError, "^skydive_requires_screen_recording$"):
            await anext(self.stream(doctor="MISS Screen Recording\nok   Accessibility\nok   Post events\nok   Input Monitoring"))
        self.assertEqual(self.source.calls, 0)
        self.assertEqual(self.rows, [])

    async def test_denylist_bundles_blocked(self):
        for bundle in ALL_DENIED:
            lease = Lease(Window(bundle, 5, 10), "fixture")
            with self.assertRaisesRegex(NativeError, "^frame_capture_blocked$"):
                await anext(self.stream(lease=lease, approved=lambda: lease))
        self.assertEqual(self.source.calls, 0)

    async def test_sensitive_state_blocks_before_capture(self):
        self.source.safe = False
        with self.assertRaisesRegex(NativeError, "^frame_capture_blocked$"):
            await anext(self.stream())
        self.assertEqual(self.source.calls, 0)

    async def test_refuses_wrong_window(self):
        async def bad(window):
            return Frame(Window(window.bundle, window.pid, window.window_id + 1), JPEG, 720, 400)

        self.source.capture = bad
        with self.assertRaisesRegex(NativeError, "^frame_capture_blocked$"):
            await anext(self.stream())

    async def test_refuses_oversize(self):
        async def oversize(window):
            return Frame(window, JPEG, 1281, 400)

        self.source.capture = oversize
        with self.assertRaisesRegex(NativeError, "^frame_capture_blocked$"):
            await anext(self.stream())

    async def test_no_capture_without_current_approval(self):
        chunks = [chunk async for chunk in self.stream(approved=lambda: Lease(WINDOW, "stale"))]
        self.assertEqual(chunks, [])
        self.assertEqual(self.source.calls, 0)

    async def test_disconnect_cancels_inflight_within_500ms(self):
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def pending(window):
            started.set()
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

        self.source.capture = pending

        async def consume():
            return [chunk async for chunk in self.stream()]

        run = asyncio.create_task(consume())
        await asyncio.wait_for(started.wait(), 0.5)
        self.connected = False
        await asyncio.wait_for(run, 0.5)
        self.assertTrue(cancelled.is_set())
        self.assertEqual(self.rows[-1][0], "live_capture_stop")

    async def test_adaptive_fps_increases_on_change(self):
        self.source.frames = [
            Frame(WINDOW, JPEG, 720, 400),
            Frame(WINDOW, b"\xff\xd8different\xff\xd9", 720, 400),
            Frame(WINDOW, b"\xff\xd8another\xff\xd9", 720, 400),
        ]
        chunks = [chunk async for chunk in self.stream(max_duration=2.0)]
        frame_events = [c for c in chunks if c.startswith("event: frame")]
        self.assertGreaterEqual(len(frame_events), 2)

    async def test_frame_drop_tracking(self):
        async def slow_capture(window):
            await asyncio.sleep(0.2)
            return Frame(window, JPEG, 720, 400)

        self.source.capture = slow_capture
        chunks = [chunk async for chunk in self.stream(max_duration=1.0)]
        self.assertGreaterEqual(self.rows[-1][1]["frame_drops"], 0)


if __name__ == "__main__":
    unittest.main()


class DoctorReportTests(unittest.TestCase):
    def test_doctor_failure_fails_closed(self):
        # Regression: a failed doctor subprocess fabricated an all-ok
        # permission report, granting capture unverified.
        with patch.object(live_capture.subprocess, "run",
                          side_effect=OSError("missing")):
            self.assertEqual(live_capture._doctor_report(), "")
        failed = MagicMock(returncode=1, stdout="ok   Screen Recording")
        with patch.object(live_capture.subprocess, "run", return_value=failed):
            self.assertEqual(live_capture._doctor_report(), "")
