"""Tests for real-time safety block."""
import asyncio
import os
import unittest
from unittest.mock import patch

from app.engine.safety_block import (
    enabled, SafetyPolicy, SafetyVerdict, SafetyGate,
    DEFAULT_POLICY, get_safety_gate, check_safety, enforce_safety,
    denylist_rule, secure_field_rule, destructive_action_rule, payment_action_rule
)
from app.native.backend import NativeError


class SafetyBlockEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_SAFETY_BLOCK": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_SAFETY_BLOCK": "off"}):
            self.assertFalse(enabled())


class SafetyVerdictTests(unittest.TestCase):
    def test_verdict_allowed(self):
        verdict = SafetyVerdict(True)
        self.assertTrue(verdict.allowed)
        self.assertIsNone(verdict.reason)
        self.assertIsNone(verdict.code)

    def test_verdict_blocked(self):
        verdict = SafetyVerdict(False, "Test reason", "test_code")
        self.assertFalse(verdict.allowed)
        self.assertEqual(verdict.reason, "Test reason")
        self.assertEqual(verdict.code, "test_code")


class SafetyRuleTests(unittest.IsolatedAsyncioTestCase):
    async def test_denylist_rule_blocks(self):
        verdict = denylist_rule("key_type", {"bundle": "com.apple.Passwords"})
        self.assertFalse(verdict.allowed)
        self.assertEqual(verdict.code, "action_blocked_by_safety")

    async def test_denylist_rule_allows_safe(self):
        verdict = denylist_rule("key_type", {"bundle": "com.apple.TextEdit"})
        self.assertTrue(verdict.allowed)

    async def test_secure_field_rule_blocks(self):
        verdict = secure_field_rule("key_type", {"text": "my password"})
        self.assertFalse(verdict.allowed)
        self.assertEqual(verdict.code, "action_blocked_by_safety")

    async def test_secure_field_rule_allows_normal(self):
        verdict = secure_field_rule("key_type", {"text": "hello world"})
        self.assertTrue(verdict.allowed)

    async def test_destructive_action_rule_blocks(self):
        verdict = destructive_action_rule("delete", {})
        self.assertFalse(verdict.allowed)
        self.assertEqual(verdict.code, "action_blocked_by_safety")

    async def test_destructive_action_rule_allows_safe(self):
        verdict = destructive_action_rule("read", {})
        self.assertTrue(verdict.allowed)

    async def test_payment_action_rule_blocks(self):
        verdict = payment_action_rule("pay", {})
        self.assertFalse(verdict.allowed)
        self.assertEqual(verdict.code, "action_blocked_by_safety")

    async def test_payment_action_rule_allows_safe(self):
        verdict = payment_action_rule("read", {})
        self.assertTrue(verdict.allowed)


class SafetyPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_policy_allows_by_default(self):
        policy = SafetyPolicy()
        verdict = await policy.check("any_action", {})
        self.assertTrue(verdict.allowed)

    async def test_policy_blocks_with_rule(self):
        policy = SafetyPolicy()
        policy.add_rule(lambda a, args: SafetyVerdict(False, "blocked", "test_code"))
        verdict = await policy.check("any_action", {})
        self.assertFalse(verdict.allowed)
        self.assertEqual(verdict.code, "test_code")

    async def test_multiple_rules_first_blocks(self):
        policy = SafetyPolicy()
        policy.add_rule(lambda a, args: SafetyVerdict(False, "first", "first_code"))
        policy.add_rule(lambda a, args: SafetyVerdict(False, "second", "second_code"))
        verdict = await policy.check("any_action", {})
        self.assertFalse(verdict.allowed)
        self.assertEqual(verdict.code, "first_code")

    async def test_default_deny(self):
        policy = SafetyPolicy()
        policy.set_default_allow(False)
        verdict = await policy.check("any_action", {})
        self.assertFalse(verdict.allowed)


class SafetyGateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_SAFETY_BLOCK": "on"}))
        # Never write to the real ~/.macagent audit log from tests.
        self.audit_record = self.enterContext(
            patch("app.engine.safety_block.audit.record"))

    async def test_gate_check_allowed(self):
        gate = SafetyGate()
        verdict = await gate.check_action("read", {"bundle": "com.apple.TextEdit"})
        self.assertTrue(verdict.allowed)

    async def test_gate_check_blocked_denylist(self):
        gate = SafetyGate()
        verdict = await gate.check_action("key_type", {"bundle": "com.apple.Passwords"})
        self.assertFalse(verdict.allowed)
        self.assertEqual(verdict.code, "action_blocked_by_safety")

    async def test_gate_check_blocked_secure_field(self):
        gate = SafetyGate()
        verdict = await gate.check_action("key_type", {"text": "my password"})
        self.assertFalse(verdict.allowed)

    async def test_gate_enforce_raises_on_block(self):
        gate = SafetyGate()
        with self.assertRaisesRegex(NativeError, "action_blocked_by_safety"):
            await gate.enforce("key_type", {"bundle": "com.apple.Passwords"})

    async def test_disabled_gate_allows_all(self):
        with patch.dict("os.environ", {"SKYDIVE_SAFETY_BLOCK": "off"}):
            gate = SafetyGate()
            verdict = await gate.check_action("key_type", {"bundle": "com.apple.Passwords"})
            self.assertTrue(verdict.allowed)

    async def test_audit_logged_on_block(self):
        gate = SafetyGate()
        verdict = await gate.check_action(
            "key_type", {"bundle": "com.apple.Passwords"}, "session-1")
        self.assertFalse(verdict.allowed)
        # Regression: asyncio was only imported under __main__, so the
        # NameError was swallowed and no audit row was ever written.
        self.audit_record.assert_called_once()
        args, kwargs = self.audit_record.call_args
        self.assertEqual(args[0], "safety_blocked_key_type")
        self.assertEqual(kwargs["run_id"], "session-1")


class GlobalSafetyGateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_SAFETY_BLOCK": "on"}))
        self.enterContext(patch("app.engine.safety_block.audit.record"))

    async def test_get_safety_gate_singleton(self):
        gate1 = get_safety_gate()
        gate2 = get_safety_gate()
        self.assertIs(gate1, gate2)

    async def test_check_safety_function(self):
        verdict = await check_safety("read", {})
        self.assertTrue(verdict.allowed)

    async def test_enforce_safety_function(self):
        with self.assertRaisesRegex(NativeError, "action_blocked_by_safety"):
            await enforce_safety("key_type", {"bundle": "com.apple.Passwords"})


if __name__ == "__main__":
    unittest.main()
