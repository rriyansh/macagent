"""Offline Phase 3 contract tests; no OS capture or upstream client invoked."""
import asyncio
import unittest
from unittest.mock import patch

from app.native.backend import NativeError, Window
from app.native.preview import Frame, preview_frames
from app.native.share import Lease

DOCTOR = "ok   Screen Recording\nok   Accessibility"
WINDOW = Window("ai.openskydive.fixture", 5, 10)
JPEG = b"\xff\xd8fixture\xff\xd9"


class Source:
    def __init__(self):
        self.calls = 0
        self.safe = True

    async def safe_window(self, window):
        return self.safe

    async def capture(self, window):
        self.calls += 1
        return Frame(window, JPEG, 720, 400)


class PreviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.lease = Lease(WINDOW, "fixture")
        self.rows = []
        self.connected = True
        self.source = Source()
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_PREVIEW": "on"}))

    async def online(self):
        return self.connected

    def stream(self, **kwargs):
        return preview_frames(**({"source": self.source, "lease": self.lease,
            "approved": lambda: self.lease, "connected": self.online, "doctor": DOCTOR,
            "audit": lambda action, data: self.rows.append((action, data)),
            "duration": 0.95} | kwargs))

    async def test_change_only_and_metadata_only(self):
        chunks = [chunk async for chunk in self.stream()]
        self.assertGreaterEqual(self.source.calls, 2)
        self.assertEqual(sum(chunk.startswith("event: frame") for chunk in chunks), 1)
        self.assertEqual([action for action, _ in self.rows], ["start", "stop"])
        self.assertEqual(self.rows[-1][1]["frames"], 1)
        self.assertEqual(self.rows[-1][1]["bytes"], len(JPEG))
        self.assertEqual(set(self.rows[-1][1]), {"target_bundle", "fps", "frames", "bytes", "duration_ms"})

    async def test_no_capture_when_disabled_without_source_or_missing_permission(self):
        with patch.dict("os.environ", {"SKYDIVE_PREVIEW": "off"}):
            with self.assertRaisesRegex(NativeError, "^skydive_preview_disabled$"):
                await anext(self.stream())
        with self.assertRaisesRegex(NativeError, "^frame_capture_blocked$"):
            await anext(self.stream(source=None))
        with self.assertRaisesRegex(NativeError, "^skydive_requires_screen_recording$"):
            await anext(self.stream(doctor="MISS Screen Recording\nok   Accessibility"))
        self.assertEqual(self.source.calls, 0)
        self.assertEqual(self.rows, [])

    async def test_denylist_and_sensitive_state_before_capture(self):
        for bundle in ("com.apple.Passwords", "com.apple.keychainaccess", "com.apple.systempreferences", "com.example.bank"):
            lease = Lease(Window(bundle, 5, 10), "fixture")
            with self.assertRaisesRegex(NativeError, "^frame_capture_blocked$"):
                await anext(self.stream(lease=lease, approved=lambda: lease))
        self.source.safe = False
        with self.assertRaisesRegex(NativeError, "^frame_capture_blocked$"):
            await anext(self.stream())
        self.assertEqual(self.source.calls, 0)

    async def test_refuses_wrong_window_and_oversize(self):
        async def bad(window):
            return Frame(Window(window.bundle, window.pid, window.window_id + 1), JPEG, 721, 400)

        self.source.capture = bad
        with self.assertRaisesRegex(NativeError, "^frame_capture_blocked$"):
            await anext(self.stream())
        async def oversize(window):
            return Frame(window, JPEG, 1281, 400)
        self.source.capture = oversize
        with self.assertRaisesRegex(NativeError, "^frame_capture_blocked$"):
            await anext(self.stream())

    async def test_no_capture_without_current_approval(self):
        chunks = [chunk async for chunk in self.stream(approved=lambda: Lease(WINDOW, "stale"))]
        self.assertEqual(chunks, [])
        self.assertEqual(self.source.calls, 0)

    async def test_disconnect_cancels_inflight_source_within_500ms(self):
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
        self.assertEqual(self.rows[-1][0], "stop")


if __name__ == "__main__":
    unittest.main()
