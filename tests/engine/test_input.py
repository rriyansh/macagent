"""Tests for broad mouse/keyboard input actions."""
import asyncio
import os
import time
import unittest
from unittest.mock import patch

from app.native.input import (
    enabled, create_input_backend, MockInputBackend, MacOSInputBackend,
    _escape_applescript_text, _validate_bundle_id,
    InputResult, MouseButton, KeyAction, TOOLS
)
from app.native.backend import NativeError


class InputEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_INPUT": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_INPUT": "off"}):
            self.assertFalse(enabled())


class MockInputBackendTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_INPUT": "on"}))
        self.backend = MockInputBackend()

    async def test_mouse_move(self):
        result = await self.backend.mouse_move(100, 200, 300)
        self.assertTrue(result.ok)
        self.assertEqual(result.action, "mouse_move")
        self.assertIn("100, 200", result.details)

    async def test_mouse_click_left(self):
        result = await self.backend.mouse_click(100, 200, MouseButton.LEFT, 1)
        self.assertTrue(result.ok)
        self.assertEqual(result.action, "mouse_click")

    async def test_mouse_click_right(self):
        result = await self.backend.mouse_click(100, 200, MouseButton.RIGHT, 1)
        self.assertTrue(result.ok)

    async def test_mouse_click_double(self):
        result = await self.backend.mouse_click(100, 200, MouseButton.LEFT, 2)
        self.assertTrue(result.ok)
        self.assertIn("x2", result.details)

    async def test_mouse_drag(self):
        result = await self.backend.mouse_drag(0, 0, 100, 100, 500)
        self.assertTrue(result.ok)
        self.assertEqual(result.action, "mouse_drag")

    async def test_mouse_scroll(self):
        result = await self.backend.mouse_scroll(100, 100, 0, -3)
        self.assertTrue(result.ok)
        self.assertEqual(result.action, "mouse_scroll")

    async def test_key_type(self):
        result = await self.backend.key_type("Hello world", 10)
        self.assertTrue(result.ok)
        self.assertEqual(result.action, "key_type")
        self.assertIn("11 chars", result.details)

    async def test_key_press(self):
        result = await self.backend.key_press("enter", KeyAction.PRESS)
        self.assertTrue(result.ok)
        self.assertEqual(result.action, "key_press")

    async def test_key_release(self):
        result = await self.backend.key_press("escape", KeyAction.RELEASE)
        self.assertTrue(result.ok)

    async def test_key_combo(self):
        result = await self.backend.key_combo("cmd,c")
        self.assertTrue(result.ok)
        self.assertEqual(result.action, "key_combo")
        self.assertIn("cmd,c", result.details)

    async def test_wait(self):
        start = time.monotonic()
        result = await self.backend.wait(100)
        elapsed = time.monotonic() - start
        self.assertTrue(result.ok)
        self.assertEqual(result.action, "wait")
        self.assertGreaterEqual(elapsed, 0.09)

    async def test_open_app(self):
        result = await self.backend.open_app("com.apple.TextEdit")
        self.assertTrue(result.ok)
        self.assertEqual(result.action, "open_app")

    async def test_focus_window(self):
        result = await self.backend.focus_window("com.apple.TextEdit", 123, 456)
        self.assertTrue(result.ok)
        self.assertEqual(result.action, "focus_window")


class MacOSInputBackendTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {
            "SKYDIVE_INPUT": "on",
            "SKYDIVE_INPUT_BACKEND": "macos",
        }))

    async def test_denylist_blocks_passwords(self):
        backend = MacOSInputBackend()
        backend._ensure_backend = lambda: None  # Skip backend creation
        with self.assertRaisesRegex(NativeError, "skydive_input_denied"):
            await backend.open_app("com.apple.Passwords")

    async def test_denylist_blocks_keychain(self):
        backend = MacOSInputBackend()
        backend._ensure_backend = lambda: None  # Skip backend creation
        with self.assertRaisesRegex(NativeError, "skydive_input_denied"):
            await backend.open_app("com.apple.keychainaccess")

    async def test_denylist_blocks_system_prefs(self):
        backend = MacOSInputBackend()
        backend._ensure_backend = lambda: None  # Skip backend creation
        with self.assertRaisesRegex(NativeError, "skydive_input_denied"):
            await backend.open_app("com.apple.systempreferences")

    async def test_key_code_mapping(self):
        backend = MacOSInputBackend()
        self.assertEqual(backend._key_code("return"), 36)
        self.assertEqual(backend._key_code("escape"), 53)
        self.assertEqual(backend._key_code("tab"), 48)
        self.assertEqual(backend._key_code("space"), 49)
        self.assertEqual(backend._key_code("up arrow"), 126)
        self.assertEqual(backend._key_code("down arrow"), 125)


class InputToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {
            "SKYDIVE_INPUT": "on",
            "SKYDIVE_INPUT_BACKEND": "mock",
        }))

    async def test_mouse_move_tool(self):
        tool = TOOLS["mouse_move"]
        result = await tool.run({"x": 100, "y": 200})
        self.assertTrue(result.startswith("OK:"))

    async def test_mouse_click_tool(self):
        tool = TOOLS["mouse_click"]
        result = await tool.run({"x": 100, "y": 200})
        self.assertTrue(result.startswith("OK:"))

    async def test_mouse_drag_tool(self):
        tool = TOOLS["mouse_drag"]
        result = await tool.run({"x1": 0, "y1": 0, "x2": 100, "y2": 100})
        self.assertTrue(result.startswith("OK:"))

    async def test_mouse_scroll_tool(self):
        tool = TOOLS["mouse_scroll"]
        result = await tool.run({"x": 100, "y": 100, "dx": 0, "dy": -3})
        self.assertTrue(result.startswith("OK:"))

    async def test_key_type_tool(self):
        tool = TOOLS["key_type"]
        result = await tool.run({"text": "Hello"})
        self.assertTrue(result.startswith("OK:"))

    async def test_key_press_tool(self):
        tool = TOOLS["key_press"]
        result = await tool.run({"key": "enter"})
        self.assertTrue(result.startswith("OK:"))

    async def test_key_combo_tool(self):
        tool = TOOLS["key_combo"]
        result = await tool.run({"keys": "cmd,c"})
        self.assertTrue(result.startswith("OK:"))

    async def test_wait_tool(self):
        tool = TOOLS["wait"]
        result = await tool.run({"duration_ms": 50})
        self.assertTrue(result.startswith("OK:"))

    async def test_open_app_tool(self):
        tool = TOOLS["open_app"]
        result = await tool.run({"bundle_id": "com.apple.TextEdit"})
        self.assertTrue(result.startswith("OK:"))

    async def test_focus_window_tool(self):
        tool = TOOLS["focus_window"]
        result = await tool.run({"bundle": "com.apple.TextEdit", "pid": 123, "window_id": 456})
        self.assertTrue(result.startswith("OK:"))

    async def test_disabled_returns_error(self):
        with patch.dict("os.environ", {"SKYDIVE_INPUT": "off"}):
            tool = TOOLS["mouse_move"]
            result = await tool.run({"x": 100, "y": 200})
            self.assertEqual(result, "ERROR: skydive_input_disabled")


if __name__ == "__main__":
    import time
    unittest.main()


class InputValidationTests(unittest.TestCase):
    def test_bundle_id_validation_blocks_applescript_injection(self):
        self.assertEqual(_validate_bundle_id("com.apple.TextEdit"),
                         "com.apple.TextEdit")
        for bad in ('com.apple.TextEdit" to activate\ndo shell script "id',
                    "TextEdit", "", "com..apple", "-com.apple"):
            with self.assertRaisesRegex(NativeError, "skydive_input_denied"):
                _validate_bundle_id(bad)

    def test_applescript_text_escaping_order(self):
        # Backslash first: a quote must not become an escaped backslash
        # followed by a string-terminating quote.
        self.assertEqual(_escape_applescript_text('a"b\\c'), 'a\\"b\\\\c')
        with self.assertRaisesRegex(NativeError, "skydive_input_denied"):
            _escape_applescript_text("line1\nline2")


class InputGuardTests(unittest.IsolatedAsyncioTestCase):
    """FIX2: native layer defends itself (mocked macOS probe)."""

    def _backend(self, target):
        from app.native.input import FocusedTarget  # noqa
        backend = MacOSInputBackend(probe=lambda: target)
        backend._ensure_backend = lambda: None
        return backend

    async def test_matching_target_with_token_dispatches(self):
        from unittest.mock import MagicMock, patch as mpatch
        from app.native.input import FocusedTarget
        backend = self._backend(FocusedTarget("com.apple.TextEdit", 7, role="AXTextArea"))
        ok = MagicMock(returncode=0, stdout="", stderr="")
        with mpatch("app.native.input.subprocess.run", return_value=ok):
            result = await backend.key_type(
                "hi", approved_bundle="com.apple.TextEdit",
                approved_window_id=7, approval_token="tok")
        self.assertTrue(result.ok)

    async def test_mismatched_window_refuses_with_audit(self):
        from unittest.mock import patch as mpatch
        from app.native.input import FocusedTarget
        backend = self._backend(FocusedTarget("com.apple.Safari", 9, role="AXTextField"))
        with mpatch("app.native.input.audit.record") as record:
            with self.assertRaisesRegex(NativeError, "input_target_mismatch"):
                await backend.key_type("hi", approved_bundle="com.apple.TextEdit",
                                       approval_token="tok")
        record.assert_called_once()

    async def test_secure_field_refuses(self):
        from app.native.input import FocusedTarget
        backend = self._backend(FocusedTarget(
            "com.apple.TextEdit", 7, role="AXSecureTextField", secure=True))
        with self.assertRaisesRegex(NativeError, "input_protected_field"):
            await backend.key_type("hi", approved_bundle="com.apple.TextEdit",
                                   approval_token="tok")

    async def test_missing_token_refuses(self):
        from app.native.input import FocusedTarget
        backend = self._backend(FocusedTarget("com.apple.TextEdit", 7, role="AXTextArea"))
        with self.assertRaisesRegex(NativeError, "input_approval_missing"):
            await backend.key_type("hi", approved_bundle="com.apple.TextEdit")


class ActionProfileTimingTests(unittest.IsolatedAsyncioTestCase):
    async def test_profile_timing_and_switch(self):
        from unittest.mock import patch as mpatch
        from app.engine.action_speed import SpeedProfile, PROFILES
        sleeps = []
        now = [100.0]
        async def fake_sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds
        backend = MockInputBackend(sleep=fake_sleep, clock=lambda: now[0])
        with mpatch.dict("os.environ", {"SKYDIVE_ACTION_SPEED": "on"}), \
             mpatch("app.engine.action_speed.load_profile",
                    return_value=SpeedProfile.DELIBERATE):
            await backend.mouse_move(1, 2)
            await backend.key_type("hi")
        deliberate = PROFILES[SpeedProfile.DELIBERATE]
        self.assertEqual(backend.calls[0][3], deliberate.mouse_move_duration_ms)
        self.assertEqual(backend.calls[1][2], deliberate.typing_delay_ms)
        self.assertEqual(sleeps, [deliberate.wait_between_actions_ms / 1000])
        with mpatch.dict("os.environ", {"SKYDIVE_ACTION_SPEED": "on"}), \
             mpatch("app.engine.action_speed.load_profile",
                    return_value=SpeedProfile.FAST):
            now[0] += 10  # long gap: no inter-action wait owed
            await backend.mouse_move(3, 4)
        self.assertEqual(backend.calls[2][3],
                         PROFILES[SpeedProfile.FAST].mouse_move_duration_ms)
