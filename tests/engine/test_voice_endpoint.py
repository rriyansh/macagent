"""Tests for voice/text toggle and unified voice endpoint."""
import asyncio
import os
import unittest
from unittest.mock import patch, AsyncMock, MagicMock

from app.native.voice import enabled as voice_enabled
from app.config import load, Settings


class VoiceTextToggleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_VOICE": "on"}))

    async def test_voice_enabled_flag(self):
        self.assertTrue(voice_enabled())

    async def test_voice_disabled_flag(self):
        with patch.dict("os.environ", {"SKYDIVE_VOICE": "off"}):
            self.assertFalse(voice_enabled())


class VoiceConfigTests(unittest.TestCase):
    def test_settings_loads_skydive_voice_flag(self):
        with patch.dict("os.environ", {
            "SKYDIVE_VOICE": "on",
            "APP_TOKEN": "test-token",
            "OLLAMA_MODEL": "qwen3:4b",
            "OLLAMA_URL": "http://localhost:11434",
        }):
            settings = load()
            self.assertTrue(settings.skydive_voice)

    def test_settings_loads_skydive_voice_flag_off(self):
        with patch.dict("os.environ", {
            "SKYDIVE_VOICE": "off",
            "APP_TOKEN": "test-token",
            "OLLAMA_MODEL": "qwen3:4b",
            "OLLAMA_URL": "http://localhost:11434",
        }):
            settings = load()
            self.assertFalse(settings.skydive_voice)

    def test_settings_loads_skydive_live_capture_flag(self):
        with patch.dict("os.environ", {
            "SKYDIVE_LIVE_CAPTURE": "on",
            "APP_TOKEN": "test-token",
            "OLLAMA_MODEL": "qwen3:4b",
            "OLLAMA_URL": "http://localhost:11434",
        }):
            settings = load()
            self.assertTrue(settings.skydive_live_capture)

    def test_settings_loads_skydive_live_capture_flag_off(self):
        with patch.dict("os.environ", {
            "SKYDIVE_LIVE_CAPTURE": "off",
            "APP_TOKEN": "test-token",
            "OLLAMA_MODEL": "qwen3:4b",
            "OLLAMA_URL": "http://localhost:11434",
        }):
            settings = load()
            self.assertFalse(settings.skydive_live_capture)


if __name__ == "__main__":
    unittest.main()
