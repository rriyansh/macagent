"""Offline permission matrix, including the Swift and Python doctor formats."""
import unittest

from app.engine.permission_preflight import permission_preflight

LABELS = {
    "screen_recording": "Screen Recording", "accessibility": "Accessibility",
    "post_events": "Post events", "input_monitoring": "Listen to input",
}


def swift_report(missing=()):
    return "\n".join(
        f"{'MISS' if key in missing else 'ok  '} {label}  (note)"
        for key, label in LABELS.items()
    )


class PermissionTests(unittest.TestCase):
    def test_each_denial_has_a_typed_code(self):
        for key in LABELS:
            with self.subTest(key=key):
                matrix, error = permission_preflight(swift_report({key}), "drive")
                self.assertEqual(matrix[key], "missing")
                self.assertEqual(error, f"skydive_requires_{key}")

    def test_all_allowed_and_microphone_unneeded(self):
        matrix, error = permission_preflight(swift_report() + "\nok   Microphone", "drive")
        self.assertIsNone(error)
        self.assertTrue(all(matrix[key] == "ok" for key in LABELS))
        # Microphone status is reported for the S15 matrix even though
        # drive mode does not require it (error stays None above).
        self.assertEqual(matrix["microphone"], "ok")

    def test_python_alias_and_indeterminate_are_fail_closed(self):
        rows = [("Screen Recording", "ok", ""), ("Accessibility", "ok", ""),
                ("Input Monitoring", "MISSING", ""), ("Post events", "ok", "")]
        matrix, error = permission_preflight(rows, "background")
        self.assertEqual(error, "skydive_requires_input_monitoring")
        self.assertEqual(matrix["input_monitoring"], "missing")
        matrix, error = permission_preflight(rows[:-2], "background")
        self.assertEqual(error, "skydive_requires_permissions")
        self.assertEqual(matrix["post_events"], "not_determined")

    def test_preview_does_not_need_input_rights_and_dry_run_never_blocks(self):
        self.assertIsNone(permission_preflight(swift_report({"post_events", "input_monitoring"}), "preview")[1])
        self.assertEqual(permission_preflight(swift_report({"screen_recording"}), "preview")[1],
                         "skydive_requires_screen_recording")
        self.assertIsNone(permission_preflight("", "dry_run")[1])

    def test_duplicate_entry_cannot_upgrade_permission(self):
        matrix, error = permission_preflight(swift_report() + "\nMISS Screen Recording", "guide")
        self.assertEqual(matrix["screen_recording"], "not_determined")
        self.assertEqual(error, "skydive_requires_screen_recording")

    def test_logged_matrix_contains_status_not_doctor_details(self):
        with self.assertLogs("app.engine.permission_preflight", level="INFO") as logs:
            permission_preflight(swift_report() + "\nprivate diagnostic", "guide", log=True)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("screen_recording", logs.output[0])
        self.assertNotIn("private diagnostic", logs.output[0])


if __name__ == "__main__":
    unittest.main()
