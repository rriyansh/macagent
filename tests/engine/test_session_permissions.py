"""S15 wiring: startup preflight -> UI matrix state with typed errors."""
import os
import unittest
from unittest import mock

from app.engine.session_controller import SessionController

LABELS = {"screen_recording": "Screen Recording", "accessibility": "Accessibility",
          "post_events": "Post Events", "input_monitoring": "Input Monitoring",
          "microphone": "Microphone"}


def doctor(missing=None):
    return "\n".join(
        f"{'MISS' if name == missing else 'ok'}   {label}"
        for name, label in LABELS.items())


class PermissionMatrixWiringTests(unittest.TestCase):
    def test_each_missing_permission_typed_error_in_ui_state(self):
        async def dispatch(action, args):
            return None
        for name in LABELS:
            controller = SessionController("s15", dispatch)
            with mock.patch.dict(os.environ, {"SKYDIVE_PERMISSION_MATRIX": "on"}):
                state = controller.startup_permission_matrix(doctor(missing=name))
            row = [r for r in state if r["name"] == name][0]
            self.assertEqual(row["status"], "missing", name)
            self.assertEqual(row["error_code"], f"skydive_requires_{name}", name)
            self.assertIn("System Settings", row["how_to_grant"], name)
            self.assertEqual(controller.permission_ui_state, state)

    def test_all_ok_and_flag_off(self):
        async def dispatch(action, args):
            return None
        controller = SessionController("s15", dispatch)
        with mock.patch.dict(os.environ, {"SKYDIVE_PERMISSION_MATRIX": "on"}):
            state = controller.startup_permission_matrix(doctor())
            self.assertTrue(all(r["error_code"] is None for r in state))
        with mock.patch.dict(os.environ, {"SKYDIVE_PERMISSION_MATRIX": "off"}):
            self.assertEqual(controller.startup_permission_matrix(doctor()), [])


if __name__ == "__main__":
    unittest.main()
