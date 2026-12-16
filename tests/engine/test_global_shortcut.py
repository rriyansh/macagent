"""Tests for global shortcut."""
import os
import unittest
from unittest.mock import patch
from pathlib import Path

from app.engine.global_shortcut import (
    enabled, ShortcutConfig, DEFAULT_SHORTCUT, load_shortcut, save_shortcut
)
from app.native.backend import NativeError


class GlobalShortcutEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_GLOBAL_SHORTCUT": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_GLOBAL_SHORTCUT": "off"}):
            self.assertFalse(enabled())


class ShortcutConfigTests(unittest.TestCase):
    def test_default_shortcut(self):
        self.assertEqual(DEFAULT_SHORTCUT.key, "Space")
        self.assertEqual(DEFAULT_SHORTCUT.modifiers, ("Control",))
        self.assertEqual(DEFAULT_SHORTCUT.to_string(), "Control+Space")

    def test_from_string(self):
        sc = ShortcutConfig.from_string("Control+Space")
        self.assertEqual(sc.key, "Space")
        self.assertEqual(sc.modifiers, ("Control",))

    def test_from_string_no_modifiers(self):
        sc = ShortcutConfig.from_string("F1")
        self.assertEqual(sc.key, "F1")
        self.assertEqual(sc.modifiers, ())

    def test_to_string(self):
        sc = ShortcutConfig(key="Space", modifiers=("Control", "Shift"))
        self.assertEqual(sc.to_string(), "Control+Shift+Space")


class ShortcutPersistenceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_GLOBAL_SHORTCUT": "on"}))
        config_file = Path.home() / ".macagent" / "global_shortcut.json"
        if config_file.is_file():
            config_file.unlink()

    async def test_load_default(self):
        sc = load_shortcut("test-device")
        self.assertEqual(sc.to_string(), "Control+Space")

    async def test_save_and_load(self):
        sc = ShortcutConfig(key="Space", modifiers=("Control", "Shift"))
        save_shortcut("test-device", sc)
        loaded = load_shortcut("test-device")
        self.assertEqual(loaded.to_string(), "Control+Shift+Space")

    async def test_disabled_returns_default(self):
        with patch.dict("os.environ", {"SKYDIVE_GLOBAL_SHORTCUT": "off"}):
            sc = load_shortcut("test-device")
            self.assertEqual(sc.to_string(), "Control+Space")


if __name__ == "__main__":
    unittest.main()
