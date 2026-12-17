"""S19 wiring: meter per action/second, soft pause + audit."""
import os
import unittest
from unittest import mock

from app.engine.session_controller import SessionController
from app.engine.usage_meter import UsageConfig
from app.native.backend import NativeError


class UsageWiringTests(unittest.IsolatedAsyncioTestCase):
    async def test_clock_past_soft_pause_pauses_and_audits(self):
        now = [1000.0]
        async def dispatch(action, args):
            return "done"
        controller = SessionController(
            "s19", dispatch,
            usage_config=UsageConfig(limit_seconds=100, limit_actions=1000,
                                     soft_pause_percent=80),
            clock=lambda: now[0])
        controller.start_session()
        with mock.patch.dict(os.environ, {"SKYDIVE_USAGE_METER": "on"}), \
                mock.patch("app.engine.session_controller.audit.record") as record:
            await controller.dispatch_action("mouse_move", {})
            self.assertEqual(controller.usage.state.session_actions, 1)
            now[0] += 85  # 85% of limit, past 80% soft pause
            controller.tick_usage()
            self.assertTrue(controller.paused)
            with self.assertRaises(NativeError) as ctx:
                await controller.dispatch_action("mouse_move", {})
            self.assertEqual(ctx.exception.code, "usage_soft_pause")
        self.assertIn("usage_soft_pause", controller.events)
        record.assert_called_once()


if __name__ == "__main__":
    unittest.main()
