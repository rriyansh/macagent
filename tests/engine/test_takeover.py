"""Tests for takeover pause functionality."""
import asyncio
import os
import unittest
from unittest.mock import patch

from app.engine.takeover import (
    enabled, create_takeover_monitor, TakeoverMonitor, MockTakeoverMonitor,
    TakeoverRegistry, check_takeover_pause, wait_for_takeover_resume, handle_takeover
)
from app.native.backend import NativeError


class TakeoverEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_TAKEOVER": "on"}))
        TakeoverRegistry._monitors.clear()

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_TAKEOVER": "off"}):
            self.assertFalse(enabled())


class MockTakeoverMonitorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_TAKEOVER": "on"}))
        TakeoverRegistry._monitors.clear()

    async def test_monitor_creation(self):
        monitor = create_takeover_monitor("test-session")
        self.assertIsInstance(monitor, MockTakeoverMonitor)

    async def test_simulate_mouse_move_pauses(self):
        monitor = create_takeover_monitor("test-session")
        self.assertFalse(monitor.is_paused())
        monitor.simulate_mouse_move()
        self.assertTrue(monitor.is_paused())

    async def test_simulate_key_press_pauses(self):
        monitor = create_takeover_monitor("test-session")
        self.assertFalse(monitor.is_paused())
        monitor.simulate_key_press()
        self.assertTrue(monitor.is_paused())

    async def test_confirm_resume(self):
        monitor = create_takeover_monitor("test-session")
        monitor.simulate_mouse_move()
        self.assertTrue(monitor.is_paused())
        result = monitor.confirm_resume()
        self.assertTrue(result)
        self.assertFalse(monitor.is_paused())

    async def test_second_takeover_pauses_again_after_resume(self):
        # Regression: confirm_resume left state.active set, so later
        # physical input never paused the agent again.
        monitor = create_takeover_monitor("test-session")
        pauses = []
        monitor.start(lambda: pauses.append(True))
        try:
            monitor.simulate_mouse_move()
            self.assertTrue(monitor.is_paused())
            self.assertTrue(monitor.confirm_resume())
            self.assertFalse(monitor.is_paused())
            monitor.simulate_key_press()
            self.assertTrue(monitor.is_paused())
            self.assertEqual(len(pauses), 2)
        finally:
            monitor.stop()

    async def test_confirm_resume_when_not_paused(self):
        monitor = create_takeover_monitor("test-session")
        result = monitor.confirm_resume()
        self.assertFalse(result)

    async def test_user_events_recorded(self):
        monitor = create_takeover_monitor("test-session")
        monitor.simulate_mouse_move()
        monitor.simulate_key_press()
        state = monitor.get_state()
        self.assertEqual(len(state.user_events), 2)
        self.assertEqual(state.user_events[0][1], "mouse_move")
        self.assertEqual(state.user_events[1][1], "key_press")

    async def test_reset(self):
        monitor = create_takeover_monitor("test-session")
        monitor.simulate_mouse_move()
        monitor.confirm_resume()
        monitor.reset()
        self.assertFalse(monitor.is_paused())
        self.assertEqual(monitor.get_state().user_events, [])

    async def test_callback_on_pause(self):
        callback_called = False
        def callback():
            nonlocal callback_called
            callback_called = True

        monitor = create_takeover_monitor("test-session")
        monitor.start(callback)
        monitor.simulate_mouse_move()
        self.assertTrue(callback_called)


class TakeoverRegistryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_TAKEOVER": "on"}))
        TakeoverRegistry._monitors.clear()

    async def test_get_or_create(self):
        monitor1 = TakeoverRegistry.get("session-1")
        monitor2 = TakeoverRegistry.get("session-1")
        self.assertIs(monitor1, monitor2)

    async def test_remove(self):
        TakeoverRegistry.get("session-1")
        TakeoverRegistry.remove("session-1")
        monitor = TakeoverRegistry.get("session-1")
        self.assertEqual(monitor.get_state().user_events, [])


class TakeoverIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_TAKEOVER": "on"}))
        TakeoverRegistry._monitors.clear()

    async def test_check_takeover_pause(self):
        monitor = TakeoverRegistry.get("session-1")
        self.assertFalse(await check_takeover_pause("session-1"))
        monitor.simulate_mouse_move()
        self.assertTrue(await check_takeover_pause("session-1"))

    async def test_wait_for_takeover_resume(self):
        monitor = TakeoverRegistry.get("session-1")
        monitor.simulate_mouse_move()
        # Resume immediately
        monitor.confirm_resume()
        result = await wait_for_takeover_resume("session-1", timeout=1.0)
        self.assertTrue(result)

    async def test_wait_for_takeover_resume_timeout(self):
        monitor = TakeoverRegistry.get("session-1")
        monitor.simulate_mouse_move()
        # Don't resume - should timeout
        result = await wait_for_takeover_resume("session-1", timeout=0.1)
        self.assertFalse(result)

    async def test_disabled_returns_false(self):
        with patch.dict("os.environ", {"SKYDIVE_TAKEOVER": "off"}):
            self.assertFalse(await check_takeover_pause("session-1"))
            self.assertTrue(await wait_for_takeover_resume("session-1"))


class HandleTakeoverTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_TAKEOVER": "on"}))
        TakeoverRegistry._monitors.clear()

    async def test_handle_takeover_pauses_and_resumes(self):
        paused = []
        resumed = []

        def pause_callback():
            paused.append(True)

        monitor = TakeoverRegistry.get("session-1")
        # Start handling in background
        task = asyncio.create_task(handle_takeover("session-1", pause_callback))
        # Give it a moment to start
        await asyncio.sleep(0.05)
        # Simulate user input
        monitor.simulate_mouse_move()
        self.assertTrue(monitor.is_paused())
        self.assertTrue(paused)
        # Confirm resume
        monitor.confirm_resume()
        # Wait for handle_takeover to complete
        await asyncio.wait_for(task, timeout=1.0)
        self.assertFalse(monitor.is_paused())
        self.assertTrue(resumed or not monitor.is_paused())


if __name__ == "__main__":
    unittest.main()
