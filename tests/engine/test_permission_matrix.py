"""Tests for permission matrix."""
import os
import unittest
from unittest.mock import patch

from app.engine.permission_matrix import (
    enabled, get_permission_matrix, get_missing_permissions, get_aggregate_error,
    PermissionStatus, PERMISSION_INFO, ERROR_CODES, AGGREGATE
)
from app.native.backend import NativeError


class PermissionMatrixEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_PERMISSION_MATRIX": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_PERMISSION_MATRIX": "off"}):
            self.assertFalse(enabled())


class PermissionMatrixTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_PERMISSION_MATRIX": "on"}))

    async def test_all_permissions_in_matrix(self):
        doctor = "ok   Screen Recording\nok   Accessibility\nok   Post events\nok   Input Monitoring\nok   Microphone"
        matrix = get_permission_matrix(doctor, "live")
        self.assertEqual(len(matrix), 5)
        names = {p.name for p in matrix}
        self.assertEqual(names, {"screen_recording", "accessibility", "post_events", "input_monitoring", "microphone"})

    async def test_missing_permissions(self):
        doctor = "ok   Screen Recording\nMISS   Accessibility\nok   Post events\nMISS   Input Monitoring\nok   Microphone"
        matrix = get_permission_matrix(doctor, "live")
        missing = get_missing_permissions(matrix)
        self.assertEqual(set(missing), {"accessibility", "input_monitoring"})

    async def test_error_codes_and_hints(self):
        doctor = "MISS   Screen Recording\nok   Accessibility"
        matrix = get_permission_matrix(doctor, "live")
        perm = [p for p in matrix if p.name == "screen_recording"][0]
        self.assertEqual(perm.status, "missing")
        self.assertEqual(perm.error_code, "skydive_requires_screen_recording")
        self.assertIsNotNone(perm.how_to_grant)
        self.assertIn("Screen & System Audio Recording", perm.how_to_grant)

    async def test_aggregate_error_single(self):
        doctor = "MISS   Accessibility\nok   Screen Recording"
        matrix = get_permission_matrix(doctor, "live")
        error = get_aggregate_error(matrix)
        self.assertEqual(error, "skydive_requires_accessibility")

    async def test_aggregate_error_multiple(self):
        doctor = "MISS   Accessibility\nMISS   Screen Recording"
        matrix = get_permission_matrix(doctor, "live")
        error = get_aggregate_error(matrix)
        self.assertEqual(error, "skydive_requires_permissions")

    async def test_microphone_missing_has_typed_code(self):
        # Regression: microphone had no ERROR_CODES entry, so the
        # aggregate lookup raised KeyError and its matrix row had no
        # error code even when the doctor reported it missing.
        doctor = ("ok   Screen Recording\nok   Accessibility\nok   Post events"
                  "\nok   Input Monitoring\nMISS   Microphone")
        matrix = get_permission_matrix(doctor, "live")
        perm = [p for p in matrix if p.name == "microphone"][0]
        self.assertEqual(perm.status, "missing")
        self.assertEqual(perm.error_code, "skydive_requires_microphone")
        self.assertEqual(get_missing_permissions(matrix), ["microphone"])
        self.assertEqual(get_aggregate_error(matrix), "skydive_requires_microphone")

    async def test_all_ok_no_error(self):
        doctor = "ok   Screen Recording\nok   Accessibility\nok   Post events\nok   Input Monitoring\nok   Microphone"
        matrix = get_permission_matrix(doctor, "live")
        error = get_aggregate_error(matrix)
        self.assertIsNone(error)

    async def test_display_names(self):
        doctor = "ok   Screen Recording"
        matrix = get_permission_matrix(doctor)
        perm = [p for p in matrix if p.name == "screen_recording"][0]
        self.assertEqual(perm.display_name, "Screen Recording")

    async def test_disabled_returns_empty(self):
        with patch.dict("os.environ", {"SKYDIVE_PERMISSION_MATRIX": "off"}):
            matrix = get_permission_matrix("MISS   Accessibility")
            self.assertEqual(matrix, [])


if __name__ == "__main__":
    unittest.main()
