"""Tests for no-retention proof."""
import os
import unittest
from unittest.mock import patch

from app.engine.no_retention import (
    enabled, assert_no_media_persisted, audit_no_retention,
    verify_capture_path_no_disk_write, verify_voice_path_no_disk_write
)
from app.native.backend import NativeError


class NoRetentionEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_NO_RETENTION": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_NO_RETENTION": "off"}):
            self.assertFalse(enabled())


class RetentionAssertionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_NO_RETENTION": "on"}))

    async def test_assert_no_media_persisted(self):
        result = assert_no_media_persisted("test_operation")
        self.assertTrue(result.passed)
        self.assertEqual(result.check_name, "no_media_persisted_test_operation")
        self.assertIn("test_operation", result.details)

    async def test_verify_capture_path(self):
        result = verify_capture_path_no_disk_write()
        self.assertTrue(result.passed)
        self.assertEqual(result.check_name, "capture_no_disk_write")
        self.assertIn("memory only", result.details)

    async def test_verify_voice_path(self):
        result = verify_voice_path_no_disk_write()
        self.assertTrue(result.passed)
        self.assertEqual(result.check_name, "voice_no_disk_write")
        self.assertIn("memory", result.details)

    async def test_audit_no_retention(self):
        # Just verify it doesn't raise
        audit_no_retention("test_op", "session-1")

    async def test_disabled_returns_passed(self):
        with patch.dict("os.environ", {"SKYDIVE_NO_RETENTION": "off"}):
            result = assert_no_media_persisted("test")
            self.assertTrue(result.passed)


if __name__ == "__main__":
    unittest.main()


class RealRetentionScanTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_NO_RETENTION": "on"}))
        import tempfile
        self.dir = tempfile.mkdtemp()

    def test_fake_frame_file_fails_with_typed_error(self):
        from pathlib import Path
        from app.engine.no_retention import (
            MediaRetentionError, start_retention_session)
        session = start_retention_session([Path(self.dir)])
        (Path(self.dir) / "frame_0001.jpg").write_bytes(b"fake")
        with self.assertRaises(MediaRetentionError) as ctx:
            assert_no_media_persisted("capture", session=session)
        self.assertEqual(ctx.exception.code, "media_retention_detected")

    def test_clean_session_passes(self):
        from pathlib import Path
        from app.engine.no_retention import start_retention_session
        session = start_retention_session([Path(self.dir)])
        result = assert_no_media_persisted("capture", session=session)
        self.assertTrue(result.passed)
