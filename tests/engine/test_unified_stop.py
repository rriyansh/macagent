"""Tests for unified stop lifecycle."""
import asyncio
import os
import unittest
from unittest.mock import patch

from app.engine.unified_stop import (
    enabled, StopManager, StopState, get_stop_manager, remove_stop_manager
)
from app.native.backend import NativeError


class UnifiedStopEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_UNIFIED_STOP": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_UNIFIED_STOP": "off"}):
            self.assertFalse(enabled())


class StopManagerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_UNIFIED_STOP": "on"}))
        remove_stop_manager("test")

    async def test_request_stop_button(self):
        mgr = get_stop_manager("test")
        self.assertFalse(mgr.is_stop_requested())
        mgr.request_stop("button")
        self.assertTrue(mgr.is_stop_requested())
        self.assertEqual(mgr.state.source, "button")

    async def test_esc_twice_within_window(self):
        mgr = get_stop_manager("test")
        mgr.record_esc_press()
        self.assertFalse(mgr.is_stop_requested())
        await asyncio.sleep(0.1)
        mgr.record_esc_press()
        self.assertTrue(mgr.is_stop_requested())
        self.assertEqual(mgr.state.source, "esc_twice")

    async def test_esc_twice_outside_window(self):
        mgr = get_stop_manager("test")
        mgr.record_esc_press()
        await asyncio.sleep(1.5)  # Outside 1s window
        mgr.record_esc_press()
        self.assertFalse(mgr.is_stop_requested())

    async def test_confirm_stop(self):
        mgr = get_stop_manager("test")
        mgr.request_stop("button")
        mgr.confirm_stop()
        self.assertTrue(mgr.state.confirmed)

    async def test_reset(self):
        mgr = get_stop_manager("test")
        mgr.request_stop("button")
        mgr.reset()
        self.assertFalse(mgr.is_stop_requested())

    async def test_callback_on_stop(self):
        mgr = get_stop_manager("test")
        called = []
        mgr.register_callback(lambda: called.append(True))
        mgr.request_stop("button")
        self.assertTrue(called)

    async def test_disabled_no_stop(self):
        with patch.dict("os.environ", {"SKYDIVE_UNIFIED_STOP": "off"}):
            mgr = get_stop_manager("test")
            mgr.request_stop("button")
            self.assertFalse(mgr.is_stop_requested())
            mgr.record_esc_press()
            mgr.record_esc_press()
            self.assertFalse(mgr.is_stop_requested())


if __name__ == "__main__":
    unittest.main()


class DoubleEscListenerTests(unittest.TestCase):
    def _listener(self, now):
        from unittest.mock import patch as mpatch
        from app.engine.unified_stop import DoubleEscListener, StopManager
        self._ctx = mpatch.dict("os.environ", {"SKYDIVE_UNIFIED_STOP": "on"})
        self._ctx.__enter__()
        self.addCleanup(self._ctx.__exit__, None, None, None)
        mgr = StopManager("s1")
        stops = []
        mgr.register_callback(lambda: stops.append(1))
        captured = {}
        class FakeListener:
            def __init__(self, on_press): captured["on_press"] = on_press
            def start(self): captured["started"] = True
            def stop(self): pass
        listener = DoubleEscListener(mgr, listener_factory=FakeListener,
                                     clock=lambda: now[0])
        listener.start()
        self.assertTrue(captured["started"])
        return listener, captured["on_press"], stops

    def test_two_esc_within_one_second_stops_once(self):
        now = [10.0]
        listener, press, stops = self._listener(now)
        press("Key.esc"); now[0] += 0.5; press("Key.esc")
        self.assertEqual(listener.stop_calls, 1)
        self.assertEqual(len(stops), 1)

    def test_two_esc_outside_one_second_does_not_stop(self):
        now = [10.0]
        listener, press, stops = self._listener(now)
        press("Key.esc"); now[0] += 1.5; press("Key.esc")
        self.assertEqual(listener.stop_calls, 0)
        self.assertEqual(stops, [])
