"""S14 wiring: every action type passes safety block pre-dispatch."""
import os
import unittest
from unittest import mock

from app.engine.session_controller import SessionController
from app.native.backend import NativeError


class SafetyWiringTests(unittest.IsolatedAsyncioTestCase):
    def make(self):
        calls = []
        async def dispatch(action, args):
            calls.append(action)
            return "done"
        return SessionController("s14", dispatch), calls

    async def test_blocked_action_raises_audits_never_dispatches(self):
        controller, calls = self.make()
        with mock.patch.dict(os.environ, {"SKYDIVE_SAFETY_BLOCK": "on"}), \
                mock.patch("app.engine.safety_block.audit.record") as record:
            for action in ("mouse_click", "key_type", "mouse_drag",
                           "mouse_scroll", "key_combo", "open_app"):
                with self.assertRaises(NativeError) as ctx:
                    await controller.dispatch_action(
                        action, {"bundle_id": "com.apple.Passwords"})
                self.assertEqual(ctx.exception.code, "action_blocked_by_safety")
        self.assertEqual(calls, [])
        self.assertEqual(record.call_count, 6)

    async def test_allowed_action_dispatches_and_flag_off_passes(self):
        controller, calls = self.make()
        with mock.patch.dict(os.environ, {"SKYDIVE_SAFETY_BLOCK": "on"}):
            await controller.dispatch_action("mouse_click", {"x": 1, "y": 2})
        with mock.patch.dict(os.environ, {"SKYDIVE_SAFETY_BLOCK": "off"}):
            await controller.dispatch_action(
                "mouse_click", {"bundle_id": "com.apple.Passwords"})
        self.assertEqual(len(calls), 2)
        self.assertIn("safety_ok:mouse_click", controller.events)


if __name__ == "__main__":
    unittest.main()
