"""Tests for minimise does not stop."""
import os
import unittest
from unittest.mock import patch

from app.engine.minimize_not_stop import (
    enabled, PanelVisibilityManager, PanelVisibility, PanelState,
    get_visibility_manager, remove_visibility_manager
)
from app.native.backend import NativeError


class MinimizeEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_MINIMIZE_NOT_STOP": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_MINIMIZE_NOT_STOP": "off"}):
            self.assertFalse(enabled())


class PanelVisibilityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_MINIMIZE_NOT_STOP": "on"}))
        remove_visibility_manager("test")

    async def test_minimize_does_not_stop_task(self):
        mgr = get_visibility_manager("test")
        mgr.set_task_running(True)
        self.assertTrue(mgr.is_task_running())
        mgr.set_visibility(PanelVisibility.MINIMIZED)
        self.assertTrue(mgr.is_minimized())
        self.assertTrue(mgr.is_task_running())  # Task still running!

    async def test_hide_does_not_stop_task(self):
        mgr = get_visibility_manager("test")
        mgr.set_task_running(True)
        mgr.set_visibility(PanelVisibility.HIDDEN)
        self.assertFalse(mgr.is_visible())
        self.assertTrue(mgr.is_task_running())

    async def test_restore_from_minimized(self):
        mgr = get_visibility_manager("test")
        mgr.set_task_running(True)
        mgr.set_visibility(PanelVisibility.MINIMIZED)
        mgr.set_visibility(PanelVisibility.VISIBLE)
        self.assertTrue(mgr.is_visible())
        self.assertTrue(mgr.is_task_running())

    async def test_disabled_ignored(self):
        with patch.dict("os.environ", {"SKYDIVE_MINIMIZE_NOT_STOP": "off"}):
            mgr = get_visibility_manager("test")
            mgr.set_task_running(True)
            mgr.set_visibility(PanelVisibility.MINIMIZED)
            # Should still work but flag controls feature
            self.assertTrue(mgr.is_task_running())


if __name__ == "__main__":
    unittest.main()
