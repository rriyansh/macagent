"""Tests for model speed tiers."""
import os
import unittest
from unittest.mock import patch
from pathlib import Path

from app.engine.model_speed import (
    enabled, ModelTier, ModelTierConfig, TIERS, DEFAULT_TIER,
    load_tier, save_tier, get_tier_config
)
from app.native.backend import NativeError


class ModelSpeedEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_MODEL_SPEED": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_MODEL_SPEED": "off"}):
            self.assertFalse(enabled())


class ModelTierTests(unittest.TestCase):
    def test_tiers_defined(self):
        self.assertEqual(ModelTier.DEFAULT.value, "default")
        self.assertEqual(ModelTier.FASTEST.value, "fastest")

    def test_tier_configs(self):
        self.assertIsInstance(TIERS[ModelTier.DEFAULT], ModelTierConfig)
        self.assertIsInstance(TIERS[ModelTier.FASTEST], ModelTierConfig)

    def test_fastest_has_lower_values(self):
        d = TIERS[ModelTier.DEFAULT]
        f = TIERS[ModelTier.FASTEST]
        self.assertLess(f.provider_timeout_s, d.provider_timeout_s)
        self.assertLess(f.max_tokens, d.max_tokens)
        self.assertLess(f.num_predict, d.num_predict)

    def test_default_tier(self):
        self.assertEqual(DEFAULT_TIER, ModelTier.DEFAULT)


class ModelTierPersistenceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_MODEL_SPEED": "on"}))
        config_file = Path.home() / ".macagent" / "model_tier.json"
        if config_file.is_file():
            config_file.unlink()

    async def test_load_default_when_no_file(self):
        tier = load_tier("test-device")
        self.assertEqual(tier, DEFAULT_TIER)

    async def test_save_and_load_tier(self):
        save_tier("test-device", ModelTier.FASTEST)
        tier = load_tier("test-device")
        self.assertEqual(tier, ModelTier.FASTEST)

    async def test_get_config_uses_saved_tier(self):
        save_tier("test-device", ModelTier.FASTEST)
        config = get_tier_config(device_id="test-device")
        self.assertEqual(config.provider_timeout_s, 15)

    async def test_disabled_returns_default(self):
        with patch.dict("os.environ", {"SKYDIVE_MODEL_SPEED": "off"}):
            config = get_tier_config(device_id="test-device")
            self.assertEqual(config.provider_timeout_s, 60)

    async def test_multiple_devices(self):
        save_tier("device1", ModelTier.FASTEST)
        save_tier("device2", ModelTier.DEFAULT)
        config1 = get_tier_config(device_id="device1")
        config2 = get_tier_config(device_id="device2")
        self.assertEqual(config1.provider_timeout_s, 15)
        self.assertEqual(config2.provider_timeout_s, 60)


if __name__ == "__main__":
    unittest.main()


try:
    import httpx  # noqa: F401
    _HAS_HTTPX = True
except ImportError:
    _HAS_HTTPX = False


@unittest.skipUnless(_HAS_HTTPX, "httpx not installed in pytest-only CI job; "
                     "provider wiring covered where requirements are installed")
class TierWiringTests(unittest.IsolatedAsyncioTestCase):
    async def test_fastest_changes_provider_request_and_default_restores(self):
        from unittest.mock import AsyncMock, MagicMock, patch as mpatch
        from app.engine.model_speed import ModelTier, MIN_MAX_TOKENS
        from app.llm import OllamaClient
        client = OllamaClient()
        resp = MagicMock(status_code=200)
        resp.json.return_value = {"message": {"content": "ok"}}
        client._http = MagicMock()
        client._http.post = AsyncMock(return_value=resp)
        with mpatch("app.llm.apply_tier_to_request",
                    side_effect=lambda t, m: __import__(
                        "app.engine.model_speed", fromlist=["x"]
                    ).apply_tier_to_request(t, m, ModelTier.FASTEST)):
            await client.complete("hi", "sys", max_tokens=300)
        kwargs = client._http.post.call_args.kwargs
        self.assertEqual(kwargs["json"]["options"]["num_predict"], MIN_MAX_TOKENS)
        self.assertEqual(kwargs["json"]["think"], False)
        self.assertEqual(kwargs["timeout"].read, 150.0)
        with mpatch("app.llm.apply_tier_to_request",
                    side_effect=lambda t, m: __import__(
                        "app.engine.model_speed", fromlist=["x"]
                    ).apply_tier_to_request(t, m, ModelTier.DEFAULT)):
            await client.complete("hi", "sys", max_tokens=300)
        kwargs = client._http.post.call_args.kwargs
        self.assertEqual(kwargs["json"]["options"]["num_predict"], 300)
        self.assertNotIn("think", kwargs["json"])
        self.assertEqual(kwargs["timeout"].read, 300.0)
