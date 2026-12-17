"""S23 wiring: waiting-on-app + exact missing permission events."""
import asyncio
import os
import unittest
from unittest import mock

from app.engine.session_controller import SessionController

ENV = {"SKYDIVE_LIMITATIONS_SURFACED": "on"}


class LimitationsWiringTests(unittest.IsolatedAsyncioTestCase):
    def make(self):
        async def dispatch(action, args):
            return None
        return SessionController("s23", dispatch)

    async def test_slow_app_emits_waiting_on_app(self):
        controller = self.make()
        async def slow_probe():
            await asyncio.sleep(5)
        with mock.patch.dict(os.environ, ENV):
            ok = await controller.check_target_app(slow_probe, timeout_s=0.05)
        self.assertFalse(ok)
        self.assertEqual(controller.limitation_events[0]["type"], "waiting_on_app")
        self.assertIn("limitation:waiting_on_app", controller.events)

    def test_missing_permission_exact_name_and_error(self):
        controller = self.make()
        doctor = ("ok   Screen Recording\nMISS   Accessibility\n"
                  "ok   Post Events\nok   Input Monitoring")
        with mock.patch.dict(os.environ, ENV):
            events = controller.surface_limitations(doctor)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "missing_permission")
        self.assertEqual(events[0]["name"], "accessibility")
        self.assertEqual(events[0]["error_code"], "skydive_requires_accessibility")


if __name__ == "__main__":
    unittest.main()
