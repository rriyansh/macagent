"""S13 wiring: countdown runs from the approval wrapper."""
import asyncio
import os
import unittest
from unittest import mock

from app.engine.session_controller import SessionController


class CountdownWiringTests(unittest.IsolatedAsyncioTestCase):
    def make(self, duration=0.2):
        calls = []

        async def dispatch(action, args):
            calls.append((action, args))
            return "done"

        return SessionController("s13", dispatch, countdown_duration=duration), calls

    async def test_cancel_mid_countdown_dispatches_nothing(self):
        controller, calls = self.make(duration=5.0)
        with mock.patch.dict(os.environ, {"SKYDIVE_CONFIRM_COUNTDOWN": "on"}):
            task = asyncio.create_task(
                controller.dispatch_action("click", {"category": "delete"}))
            await asyncio.sleep(0.05)
            self.assertTrue(controller.countdown.is_active())
            await controller.cancel_countdown()
            result = await task
        self.assertIsNone(result)
        self.assertEqual(calls, [])

    async def test_countdown_finish_dispatches_once(self):
        controller, calls = self.make(duration=0.05)
        with mock.patch.dict(os.environ, {"SKYDIVE_CONFIRM_COUNTDOWN": "on"}):
            result = await controller.dispatch_action(
                "key_type", {"category": "send", "text": "hi"})
        self.assertEqual(result, "done")
        self.assertEqual(len(calls), 1)

    async def test_flag_off_and_safe_action_dispatch_immediately(self):
        controller, calls = self.make(duration=5.0)
        with mock.patch.dict(os.environ, {"SKYDIVE_CONFIRM_COUNTDOWN": "off"}):
            await controller.dispatch_action("click", {"category": "pay"})
        with mock.patch.dict(os.environ, {"SKYDIVE_CONFIRM_COUNTDOWN": "on"}):
            await controller.dispatch_action("mouse_move", {"x": 1, "y": 2})
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
