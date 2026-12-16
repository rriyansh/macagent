"""Tests for action speed profiles."""
import os
import json
import unittest
from unittest.mock import patch
from pathlib import Path

from app.engine.action_speed import (
    enabled, SpeedProfile, ActionSpeedConfig, PROFILES, DEFAULT_PROFILE,
    load_profile, save_profile, get_config
)
from app.native.backend import NativeError


class ActionSpeedEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_ACTION_SPEED": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_ACTION_SPEED": "off"}):
            self.assertFalse(enabled())


class SpeedProfileTests(unittest.TestCase):
    def test_all_profiles_defined(self):
        self.assertEqual(SpeedProfile.DELIBERATE.value, "deliberate")
        self.assertEqual(SpeedProfile.BALANCED.value, "balanced")
        self.assertEqual(SpeedProfile.FAST.value, "fast")

    def test_profile_configs(self):
        self.assertIsInstance(PROFILES[SpeedProfile.DELIBERATE], ActionSpeedConfig)
        self.assertIsInstance(PROFILES[SpeedProfile.BALANCED], ActionSpeedConfig)
        self.assertIsInstance(PROFILES[SpeedProfile.FAST], ActionSpeedConfig)

    def test_deliberate_is_slowest(self):
        d = PROFILES[SpeedProfile.DELIBERATE]
        b = PROFILES[SpeedProfile.BALANCED]
        f = PROFILES[SpeedProfile.FAST]
        self.assertGreater(d.mouse_move_duration_ms, b.mouse_move_duration_ms)
        self.assertGreater(b.mouse_move_duration_ms, f.mouse_move_duration_ms)
        self.assertGreater(d.typing_delay_ms, b.typing_delay_ms)
        self.assertGreater(b.typing_delay_ms, f.typing_delay_ms)

    def test_default_profile(self):
        self.assertEqual(DEFAULT_PROFILE, SpeedProfile.BALANCED)


class ProfilePersistenceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_ACTION_SPEED": "on"}))
        config_file = Path.home() / ".macagent" / "action_speed.json"
        if config_file.is_file():
            config_file.unlink()

    async def test_load_default_when_no_file(self):
        profile = load_profile("test-device")
        self.assertEqual(profile, DEFAULT_PROFILE)

    async def test_save_and_load_profile(self):
        save_profile("test-device", SpeedProfile.FAST)
        profile = load_profile("test-device")
        self.assertEqual(profile, SpeedProfile.FAST)

    async def test_get_config_uses_saved_profile(self):
        save_profile("test-device", SpeedProfile.DELIBERATE)
        config = get_config(device_id="test-device")
        self.assertEqual(config.mouse_move_duration_ms, 1000)

    async def test_disabled_returns_default(self):
        with patch.dict("os.environ", {"SKYDIVE_ACTION_SPEED": "off"}):
            config = get_config(device_id="test-device")
            self.assertEqual(config.mouse_move_duration_ms, 500)  # Balanced default

    async def test_multiple_devices(self):
        save_profile("device1", SpeedProfile.FAST)
        save_profile("device2", SpeedProfile.DELIBERATE)
        config1 = get_config(device_id="device1")
        config2 = get_config(device_id="device2")
        self.assertEqual(config1.mouse_move_duration_ms, 100)
        self.assertEqual(config2.mouse_move_duration_ms, 1000)


if __name__ == "__main__":
    unittest.main()
