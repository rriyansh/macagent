"""S11 wiring: closing panel does not stop the task."""
import os
import unittest
from unittest import mock

from app.engine.session_controller import SessionController


class MinimizeWiringTests(unittest.IsolatedAsyncioTestCase):
    async def test_close_panel_task_continues_running_visible(self):
        sent, dispatched = [], []
        async def dispatch(action, args):
            dispatched.append(action)
            return "done"
        controller = SessionController("s11", dispatch)
        controller.attach_panel(sender=sent.append)
        controller.start_session()
        with mock.patch.dict(os.environ, {"SKYDIVE_MINIMIZE_NOT_STOP": "on",
                                          "SKYDIVE_FLOATING_PANEL": "on"}):
            controller._panel_manager.create_panel()
            state = controller.close_panel()
            # Task still accepts/dispatches actions after panel close.
            await controller.dispatch_action("mouse_move", {"x": 1, "y": 1})
        self.assertTrue(state["minimized"])
        self.assertTrue(state["task_running"])
        self.assertTrue(state["running_indicator_visible"])
        self.assertTrue(controller.running)
        self.assertEqual(dispatched, ["mouse_move"])
        self.assertEqual(sent[-1]["cmd"], "minimize")


if __name__ == "__main__":
    unittest.main()
