"""Tests for usage meter."""
import os
import unittest
from unittest.mock import patch

from app.engine.usage_meter import (
    enabled, UsageMeter, UsageConfig, UsageState, get_usage_meter, remove_usage_meter
)
from app.native.backend import NativeError


class UsageMeterEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_USAGE_METER": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_USAGE_METER": "off"}):
            self.assertFalse(enabled())


class UsageMeterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_USAGE_METER": "on"}))
        remove_usage_meter("test")

    async def test_record_action(self):
        meter = get_usage_meter("test", UsageConfig(limit_actions=100))
        notices = meter.record_action()
        self.assertEqual(notices, [])
        self.assertEqual(meter.state.session_actions, 1)

    async def test_notices_at_thresholds(self):
        meter = get_usage_meter("test", UsageConfig(limit_actions=100))
        all_notices = []
        for i in range(100):
            notices = meter.record_action()
            all_notices.extend(notices)
        # Should hit 10%, 25%, 50%, 75%, 90%
        self.assertTrue(len(all_notices) >= 1)
        self.assertIn(10, all_notices)
        self.assertIn(25, all_notices)
        self.assertIn(50, all_notices)
        self.assertIn(75, all_notices)
        self.assertIn(90, all_notices)

    async def test_soft_pause(self):
        meter = get_usage_meter("test", UsageConfig(limit_actions=5, soft_pause_percent=80))
        for i in range(5):
            meter.record_action()
        self.assertTrue(meter.is_paused())

    async def test_update_time(self):
        meter = get_usage_meter("test", UsageConfig(limit_seconds=10))
        notices = meter.update_time()
        self.assertEqual(notices, [])

    async def test_get_usage_percent(self):
        meter = get_usage_meter("test", UsageConfig(limit_seconds=100, limit_actions=50))
        meter.record_action()
        meter.record_action()
        pct = meter.get_usage_percent()
        self.assertGreaterEqual(pct, 0)

    async def test_reset_session(self):
        meter = get_usage_meter("test")
        meter.record_action()
        meter.reset_session()
        self.assertEqual(meter.state.session_actions, 0)

    async def test_to_dict(self):
        meter = get_usage_meter("test")
        meter.record_action()
        d = meter.to_dict()
        self.assertIn("session_actions", d)
        self.assertIn("usage_percent", d)
        self.assertIn("paused", d)

    async def test_disabled_works(self):
        with patch.dict("os.environ", {"SKYDIVE_USAGE_METER": "off"}):
            meter = get_usage_meter("test")
            meter.record_action()
            self.assertEqual(meter.state.session_actions, 1)


if __name__ == "__main__":
    unittest.main()
