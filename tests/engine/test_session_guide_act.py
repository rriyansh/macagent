"""S21 wiring: Guide zero input, Act one approved dispatch."""
import os
import unittest
from unittest import mock

from app.engine import overlay
from app.engine.session_controller import SessionController
from app.native.backend import NativeError

ENV = {"SKYDIVE_GUIDE_ACT": "on", "SKYDIVE_OVERLAY": "on"}


class GuideActWiringTests(unittest.IsolatedAsyncioTestCase):
    async def test_guide_draws_zero_input_act_dispatches_once(self):
        dispatched, sent = [], []
        async def dispatch(action, args):
            dispatched.append(action)
            return "done"
        controller = SessionController("s21", dispatch)
        controller.overlay.renderer = overlay.OverlayRenderer(sender=sent.append)
        with mock.patch.dict(os.environ, ENV):
            controller.set_mode("guide")
            await controller.guide("Click here", [overlay.create_circle(10, 10, 5)])
            self.assertEqual(dispatched, [])
            self.assertEqual(sent[0]["cmd"], "draw")
            with self.assertRaises(NativeError):
                await controller.dispatch_action("mouse_click", {})
            controller.set_mode("act")
            with self.assertRaises(NativeError):
                await controller.act("mouse_click", {"x": 1}, approved=False)
            self.assertEqual(dispatched, [])
            await controller.act("mouse_click", {"x": 1}, approved=True)
        self.assertEqual(dispatched, ["mouse_click"])


if __name__ == "__main__":
    unittest.main()
