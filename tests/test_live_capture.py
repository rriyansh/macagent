import asyncio
import unittest
from unittest.mock import patch

from app.live_session.core import SessionDenied
from app.live_session.live_capture import CapturePump
from app.native.backend import Window
from app.native.preview import Frame
from app.native.share import Lease

WINDOW = Window("ai.openskydive.fixture", 12, 42)
LEASE = Lease(WINDOW, "test-generation")


class FakeSource:
    def __init__(self, *, safe=True, repeat=False):
        self.safe, self.repeat = safe, repeat
        self.calls = 0

    async def safe_window(self, window):
        return self.safe

    async def capture(self, window):
        self.calls += 1
        raw = b"\xff\xd8" + bytes([1 if self.repeat else self.calls]) + b"\xff\xd9"
        return Frame(window, raw, 800, 600)


class CaptureTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_off_and_no_unverified_real_source(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(SessionDenied, "live_capture_disabled"):
                async with CapturePump(FakeSource(), LEASE, approved=lambda: LEASE):
                    pass
        with patch.dict("os.environ", {"SKYDIVE_LIVE_CAPTURE": "on"}):
            with self.assertRaisesRegex(SessionDenied, "frame_capture_blocked"):
                async with CapturePump(None, LEASE, approved=lambda: LEASE):
                    pass

    async def test_frames_continue_while_action_runs_and_slow_consumers_drop(self):
        source = FakeSource()
        with patch.dict("os.environ", {"SKYDIVE_LIVE_CAPTURE": "on"}):
            async with CapturePump(source, LEASE, approved=lambda: LEASE) as pump:
                first = await asyncio.wait_for(pump.next_frame(), 0.8)
                pump.mark_action_dispatched()
                async def slow_action():
                    await asyncio.sleep(1.1)
                await slow_action()
                later = await asyncio.wait_for(pump.next_frame(), 0.8)
                self.assertNotEqual(first.jpeg, later.jpeg)
                metrics = pump.metrics()
                self.assertGreaterEqual(source.calls, 3)
                self.assertGreaterEqual(metrics.dropped_frames, 1)
                self.assertIsNotNone(metrics.first_frame_ms)
                self.assertIsNotNone(metrics.first_action_after_frame_ms)
                self.assertIsNotNone(metrics.action_to_next_frame_ms)
                self.assertIn(metrics.fps_budget, range(1, 6))
            with self.assertRaisesRegex(SessionDenied, "capture_stopped"):
                await pump.next_frame()

    async def test_disconnect_cancels_inflight_source_and_wakes_reader(self):
        entered = asyncio.Event()
        cancelled = asyncio.Event()

        class BlockingSource(FakeSource):
            async def capture(self, window):
                entered.set()
                try:
                    await asyncio.Future()
                finally:
                    cancelled.set()

        connected = True
        with patch.dict("os.environ", {"SKYDIVE_LIVE_CAPTURE": "on"}):
            async with CapturePump(BlockingSource(), LEASE, approved=lambda: LEASE,
                                   connected=lambda: connected) as pump:
                await asyncio.wait_for(entered.wait(), 0.5)
                connected = False
                await asyncio.wait_for(cancelled.wait(), 0.5)
                with self.assertRaisesRegex(SessionDenied, "capture_disconnected"):
                    await asyncio.wait_for(pump.next_frame(), 0.5)

    async def test_revocation_during_privacy_check_never_reads_pixels(self):
        current = LEASE

        class RevokedSource(FakeSource):
            async def safe_window(self, window):
                nonlocal current
                current = Lease(WINDOW, "revoked")
                return True

        source = RevokedSource()
        with patch.dict("os.environ", {"SKYDIVE_LIVE_CAPTURE": "on"}):
            async with CapturePump(source, LEASE, approved=lambda: current) as pump:
                with self.assertRaisesRegex(SessionDenied, "capture_approval_changed"):
                    await asyncio.wait_for(pump.next_frame(), 0.5)
        self.assertEqual(source.calls, 0)

    async def test_duplicate_frames_are_not_delivered(self):
        source = FakeSource(repeat=True)
        with patch.dict("os.environ", {"SKYDIVE_LIVE_CAPTURE": "on"}):
            async with CapturePump(source, LEASE, approved=lambda: LEASE) as pump:
                await asyncio.wait_for(pump.next_frame(), 0.8)
                with self.assertRaises(TimeoutError):
                    await asyncio.wait_for(pump.next_frame(), 0.7)
                self.assertGreaterEqual(pump.metrics().unchanged_frames, 1)

    async def test_sensitive_scope_is_checked_before_capture(self):
        source = FakeSource(safe=False)
        with patch.dict("os.environ", {"SKYDIVE_LIVE_CAPTURE": "on"}):
            async with CapturePump(source, LEASE, approved=lambda: LEASE) as pump:
                with self.assertRaisesRegex(SessionDenied, "frame_capture_blocked"):
                    await asyncio.wait_for(pump.next_frame(), 0.8)
        self.assertEqual(source.calls, 0)

    async def test_revoking_approval_drops_buffered_frame(self):
        current = LEASE
        with patch.dict("os.environ", {"SKYDIVE_LIVE_CAPTURE": "on"}):
            async with CapturePump(FakeSource(), LEASE, approved=lambda: current) as pump:
                await asyncio.wait_for(pump.next_frame(), 0.8)
                current = Lease(WINDOW, "different-generation")
                with self.assertRaisesRegex(SessionDenied, "capture_approval_changed"):
                    await asyncio.wait_for(pump.next_frame(), 0.8)


if __name__ == "__main__":
    unittest.main()
