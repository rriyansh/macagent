"""Tests for Guide and Act modes."""
import os
import unittest
from unittest.mock import patch

from app.engine.guide_act import (
    enabled, GuideActController, Mode, GuideAction, ActAction,
    get_controller, remove_controller
)
from app.native.backend import NativeError


class GuideActEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_GUIDE_ACT": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_GUIDE_ACT": "off"}):
            self.assertFalse(enabled())


class ModeEnumTests(unittest.TestCase):
    def test_mode_values(self):
        self.assertEqual(Mode.GUIDE.value, "guide")
        self.assertEqual(Mode.ACT.value, "act")


class GuideActionTests(unittest.TestCase):
    def test_guide_action_creation(self):
        action = GuideAction("Click the button", [{"type": "circle", "x": 100, "y": 100}], True)
        self.assertEqual(action.description, "Click the button")
        self.assertEqual(len(action.overlay_shapes), 1)
        self.assertTrue(action.wait_for_user)


class ActActionTests(unittest.TestCase):
    def test_act_action_creation(self):
        action = ActAction("mouse_click", {"x": 100, "y": 200}, True)
        self.assertEqual(action.action, "mouse_click")
        self.assertEqual(action.args["x"], 100)
        self.assertTrue(action.requires_approval)


class GuideActControllerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_GUIDE_ACT": "on"}))
        remove_controller("test")

    async def test_controller_creation(self):
        controller = GuideActController("test")
        self.assertEqual(controller.mode, Mode.GUIDE)

    async def test_set_mode(self):
        controller = GuideActController("test")
        controller.set_mode(Mode.ACT)
        self.assertEqual(controller.mode, Mode.ACT)

    async def test_guide_creates_action(self):
        controller = GuideActController("test")
        action = await controller.guide("Click the button", [{"type": "circle"}])
        self.assertIsInstance(action, GuideAction)
        self.assertEqual(action.description, "Click the button")

    async def test_act_requires_act_mode(self):
        controller = GuideActController("test")
        with self.assertRaisesRegex(NativeError, "skydive_act_mode_required"):
            await controller.act("mouse_click", {"x": 100, "y": 200})

    async def test_act_in_act_mode(self):
        controller = GuideActController("test")
        controller.set_mode(Mode.ACT)
        action = await controller.act("mouse_click", {"x": 100, "y": 200})
        self.assertIsInstance(action, ActAction)
        self.assertEqual(action.action, "mouse_click")

    async def test_approval_gate_releases_pending_act_once(self):
        controller = GuideActController("test")
        controller.set_mode(Mode.ACT)
        action = await controller.act("mouse_click", {"x": 1, "y": 2})
        self.assertIs(controller.approve_pending_act(), action)
        self.assertIsNone(controller.approve_pending_act())

    async def test_reject_pending_act_discards_it(self):
        controller = GuideActController("test")
        controller.set_mode(Mode.ACT)
        await controller.act("mouse_click", {"x": 1, "y": 2})
        self.assertIsNotNone(controller.reject_pending_act())
        self.assertIsNone(controller.pending_act)

    async def test_disabled_raises(self):
        with patch.dict("os.environ", {"SKYDIVE_GUIDE_ACT": "off"}):
            controller = GuideActController("test")
            with self.assertRaisesRegex(NativeError, "skydive_guide_act_disabled"):
                await controller.guide("test")


class RegistryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_GUIDE_ACT": "on"}))
        remove_controller("test")

    async def test_get_controller_singleton(self):
        c1 = get_controller("test")
        c2 = get_controller("test")
        self.assertIs(c1, c2)

    async def test_remove_controller(self):
        get_controller("test")
        remove_controller("test")
        c = get_controller("test")
        self.assertEqual(c.mode, Mode.GUIDE)


if __name__ == "__main__":
    unittest.main()
