"""Tests for floating panel."""
import os
import unittest
from unittest.mock import patch

from app.engine.floating_panel import (
    enabled, FloatingPanel, PanelManager, PanelPosition, PanelState,
    get_panel_manager, remove_panel_manager
)
from app.native.backend import NativeError


class FloatingPanelEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_FLOATING_PANEL": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_FLOATING_PANEL": "off"}):
            self.assertFalse(enabled())


class PanelPositionTests(unittest.TestCase):
    def test_positions(self):
        self.assertEqual(PanelPosition.TOP_CENTER.value, "top_center")
        self.assertEqual(PanelPosition.TOP_LEFT.value, "top_left")
        self.assertEqual(PanelPosition.TOP_RIGHT.value, "top_right")
        self.assertEqual(PanelPosition.BOTTOM_LEFT.value, "bottom_left")
        self.assertEqual(PanelPosition.BOTTOM_RIGHT.value, "bottom_right")


class PanelStateTests(unittest.TestCase):
    def test_states(self):
        self.assertEqual(PanelState.EXPANDED.value, "expanded")
        self.assertEqual(PanelState.MINIMIZED.value, "minimized")
        self.assertEqual(PanelState.HIDDEN.value, "hidden")


class FloatingPanelTests(unittest.TestCase):
    def test_panel_creation(self):
        panel = FloatingPanel(
            id="test123",
            session_id="session1",
            title="Test Panel",
        )
        self.assertEqual(panel.id, "test123")
        self.assertEqual(panel.session_id, "session1")
        self.assertEqual(panel.title, "Test Panel")
        self.assertEqual(panel.state, PanelState.EXPANDED)
        self.assertEqual(panel.position, PanelPosition.TOP_CENTER)

    def test_to_dict(self):
        panel = FloatingPanel(id="test123", session_id="session1")
        d = panel.to_dict()
        self.assertEqual(d["id"], "test123")
        self.assertEqual(d["session_id"], "session1")
        self.assertEqual(d["state"], "expanded")
        self.assertEqual(d["position"], "top_center")


class PanelManagerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_FLOATING_PANEL": "on"}))
        remove_panel_manager("test")

    async def test_create_panel(self):
        manager = get_panel_manager("test")
        panel = manager.create_panel("Test Panel")
        self.assertIsNotNone(panel)
        self.assertEqual(panel.title, "Test Panel")
        self.assertEqual(manager.get_panel(), panel)

    async def test_update_position(self):
        manager = get_panel_manager("test")
        manager.create_panel()
        manager.update_position(100, 200)
        panel = manager.get_panel()
        self.assertEqual(panel.x, 100)
        self.assertEqual(panel.y, 200)

    async def test_update_state_minimize(self):
        manager = get_panel_manager("test")
        manager.create_panel()
        manager.update_state(PanelState.MINIMIZED)
        panel = manager.get_panel()
        self.assertEqual(panel.state, PanelState.MINIMIZED)

    async def test_update_state_expand(self):
        manager = get_panel_manager("test")
        manager.create_panel()
        manager.update_state(PanelState.MINIMIZED)
        manager.update_state(PanelState.EXPANDED)
        panel = manager.get_panel()
        self.assertEqual(panel.state, PanelState.EXPANDED)

    async def test_update_content(self):
        manager = get_panel_manager("test")
        manager.create_panel()
        manager.update_content({"mode": "guide", "step": 1})
        panel = manager.get_panel()
        self.assertEqual(panel.content["mode"], "guide")
        self.assertEqual(panel.content["step"], 1)

    async def test_destroy(self):
        manager = get_panel_manager("test")
        manager.create_panel()
        manager.destroy()
        self.assertIsNone(manager.get_panel())

    async def test_disabled_raises(self):
        with patch.dict("os.environ", {"SKYDIVE_FLOATING_PANEL": "off"}):
            manager = get_panel_manager("test")
            with self.assertRaisesRegex(NativeError, "skydive_floating_panel_disabled"):
                manager.create_panel()

    async def test_registry_singleton(self):
        m1 = get_panel_manager("test")
        m2 = get_panel_manager("test")
        self.assertIs(m1, m2)

    async def test_remove_panel_manager(self):
        get_panel_manager("test")
        remove_panel_manager("test")
        m = get_panel_manager("test")
        self.assertIsNone(m.get_panel())


if __name__ == "__main__":
    unittest.main()


class PanelControllerTests(unittest.TestCase):
    def test_show_minimize_and_actions_forwarded(self):
        from unittest.mock import patch as mpatch
        from app.engine.floating_panel import (
            NS_FLOATING_WINDOW_LEVEL, PanelController, PanelManager, PanelState)
        sent, actions = [], []
        with mpatch.dict("os.environ", {"SKYDIVE_FLOATING_PANEL": "on"}):
            manager = PanelManager("s1")
            manager.create_panel()
            ctl = PanelController(manager, sender=sent.append,
                                  on_stop=lambda: actions.append("stop"),
                                  on_pause=lambda: actions.append("pause"))
            ctl.show()
            ctl.minimize()
            ctl.handle_action("pause")
            ctl.handle_action("stop")
        self.assertEqual(sent[0]["cmd"], "show")
        self.assertEqual(sent[0]["panel"]["position"], "top_center")
        self.assertEqual(sent[0]["panel"]["level"], NS_FLOATING_WINDOW_LEVEL)
        self.assertEqual(sent[0]["panel"]["actions"], ["stop", "pause"])
        self.assertTrue(sent[0]["panel"]["draggable"])
        self.assertEqual(sent[1]["cmd"], "minimize")
        self.assertEqual(manager.get_panel().state, PanelState.MINIMIZED)
        self.assertEqual(actions, ["pause", "stop"])
