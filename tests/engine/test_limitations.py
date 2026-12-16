"""Tests for limitations surfaced."""
import os
import unittest
from unittest.mock import patch

from app.engine.limitations import (
    enabled, detect_limitations, get_primary_limitation, LimitationType, Limitation
)
from app.native.backend import NativeError


class LimitationsEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_LIMITATIONS_SURFACED": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_LIMITATIONS_SURFACED": "off"}):
            self.assertFalse(enabled())


class DetectLimitationsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_LIMITATIONS_SURFACED": "on"}))

    async def test_missing_permission_detected(self):
        doctor = "ok   Screen Recording\nMISS   Accessibility\nok   Post events\nok   Input Monitoring"
        limits = detect_limitations(doctor, mode="live")
        self.assertTrue(any(l.type == LimitationType.MISSING_PERMISSION for l in limits))
        perm_limits = [l for l in limits if l.type == LimitationType.MISSING_PERMISSION]
        self.assertEqual(len(perm_limits), 1)
        self.assertEqual(perm_limits[0].name, "accessibility")

    async def test_waiting_on_app_detected(self):
        limits = detect_limitations(None, app_responsive=False)
        self.assertTrue(any(l.type == LimitationType.WAITING_ON_APP for l in limits))
        wait_limits = [l for l in limits if l.type == LimitationType.WAITING_ON_APP]
        self.assertEqual(wait_limits[0].message, "Waiting on app to respond")

    async def test_model_unavailable_detected(self):
        limits = detect_limitations(None, model_ready=False)
        self.assertTrue(any(l.type == LimitationType.MODEL_UNAVAILABLE for l in limits))

    async def test_slow_network_detected(self):
        limits = detect_limitations(None, network_latency_ms=10000)
        self.assertTrue(any(l.type == LimitationType.SLOW_NETWORK for l in limits))

    async def test_multiple_permissions_missing(self):
        doctor = "MISS   Screen Recording\nMISS   Accessibility\nok   Post events\nok   Input Monitoring"
        limits = detect_limitations(doctor, mode="live")
        perm_limits = [l for l in limits if l.type == LimitationType.MISSING_PERMISSION]
        self.assertEqual(len(perm_limits), 2)

    async def test_disabled_returns_empty(self):
        with patch.dict("os.environ", {"SKYDIVE_LIMITATIONS_SURFACED": "off"}):
            limits = detect_limitations("MISS   Accessibility")
            self.assertEqual(limits, [])


class PrimaryLimitationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_LIMITATIONS_SURFACED": "on"}))

    async def test_priority_order(self):
        # Permission > Waiting > Model > Network
        doctor = "MISS   Accessibility"
        limits = detect_limitations(doctor, app_responsive=False, model_ready=False, network_latency_ms=10000)
        primary = get_primary_limitation(limits)
        self.assertEqual(primary.type, LimitationType.MISSING_PERMISSION)

    async def test_waiting_over_model(self):
        limits = detect_limitations(None, app_responsive=False, model_ready=False)
        primary = get_primary_limitation(limits)
        self.assertEqual(primary.type, LimitationType.WAITING_ON_APP)

    async def test_model_over_network(self):
        limits = detect_limitations(None, model_ready=False, network_latency_ms=10000)
        primary = get_primary_limitation(limits)
        self.assertEqual(primary.type, LimitationType.MODEL_UNAVAILABLE)

    async def test_empty_returns_none(self):
        primary = get_primary_limitation([])
        self.assertIsNone(primary)


class LimitationActionableTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_LIMITATIONS_SURFACED": "on"}))

    async def test_permission_actionable(self):
        doctor = "MISS   Accessibility"
        limits = detect_limitations(doctor)
        perm = [l for l in limits if l.type == LimitationType.MISSING_PERMISSION][0]
        self.assertTrue(perm.actionable)
        self.assertIsNotNone(perm.suggested_action)
        self.assertIn("System Settings", perm.suggested_action)

    async def test_waiting_actionable(self):
        limits = detect_limitations(None, app_responsive=False)
        wait = [l for l in limits if l.type == LimitationType.WAITING_ON_APP][0]
        self.assertTrue(wait.actionable)
        self.assertIn("Bring the target app", wait.suggested_action)


if __name__ == "__main__":
    unittest.main()
