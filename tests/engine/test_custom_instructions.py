"""Tests for custom instructions."""
import os
import unittest
from unittest.mock import patch
from pathlib import Path

from app.engine.custom_instructions import (
    enabled, load_instructions, save_instructions, inject_into_system_prompt
)
from app.native.backend import NativeError


class CustomInstructionsEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_CUSTOM_INSTRUCTIONS": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_CUSTOM_INSTRUCTIONS": "off"}):
            self.assertFalse(enabled())


class CustomInstructionsPersistenceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_CUSTOM_INSTRUCTIONS": "on"}))
        config_file = Path.home() / ".macagent" / "custom_instructions.json"
        if config_file.is_file():
            config_file.unlink()

    async def test_load_default_empty(self):
        instructions = load_instructions("test-user")
        self.assertEqual(instructions, "")

    async def test_save_and_load(self):
        save_instructions("test-user", "Always use dark mode.")
        instructions = load_instructions("test-user")
        self.assertEqual(instructions, "Always use dark mode.")

    async def test_inject_into_prompt(self):
        save_instructions("test-user", "Be concise.")
        base = "You are a helpful assistant."
        injected = inject_into_system_prompt(base, "test-user")
        self.assertIn("CUSTOM INSTRUCTIONS", injected)
        self.assertIn("Be concise.", injected)

    async def test_disabled_returns_empty(self):
        with patch.dict("os.environ", {"SKYDIVE_CUSTOM_INSTRUCTIONS": "off"}):
            instructions = load_instructions("test-user")
            self.assertEqual(instructions, "")

    async def test_multiple_users(self):
        save_instructions("user1", "Use dark mode.")
        save_instructions("user2", "Prefer light mode.")
        self.assertEqual(load_instructions("user1"), "Use dark mode.")
        self.assertEqual(load_instructions("user2"), "Prefer light mode.")


if __name__ == "__main__":
    unittest.main()
