"""Real-time safety block - pre-dispatch policy for all action types."""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import Callable

from ..native.backend import NativeError
from .. import audit


def enabled() -> bool:
    return os.getenv("SKYDIVE_SAFETY_BLOCK", "off") == "on"


@dataclass(frozen=True)
class SafetyVerdict:
    allowed: bool
    reason: str | None = None
    code: str | None = None


class SafetyPolicy:
    def __init__(self):
        self._rules: list[Callable[[str, dict], SafetyVerdict]] = []
        self._default_allow = True

    def add_rule(self, rule: Callable[[str, dict], SafetyVerdict]) -> None:
        self._rules.append(rule)

    def set_default_allow(self, allow: bool) -> None:
        self._default_allow = allow

    async def check(self, action: str, args: dict) -> SafetyVerdict:
        if not self._default_allow:
            return SafetyVerdict(False, "Default deny policy", "action_blocked_by_safety")
        for rule in self._rules:
            verdict = rule(action, args)
            if not verdict.allowed:
                return verdict
        return SafetyVerdict(True)


# Built-in safety rules
def denylist_rule(action: str, args: dict) -> SafetyVerdict:
    """Block actions targeting denylisted applications."""
    denylist = {
        "com.apple.Passwords", "com.apple.keychainaccess",
        "com.apple.systempreferences", "com.apple.SystemPreferences",
        "com.apple.ActivityMonitor", "com.apple.KeychainAccess",
        "com.apple.SecurityAgent", "com.apple.authd",
    }
    bundle = args.get("bundle") or args.get("bundle_id") or args.get("app")
    if bundle in denylist:
        return SafetyVerdict(False, "Target application is on safety denylist", "action_blocked_by_safety")
    return SafetyVerdict(True)


def secure_field_rule(action: str, args: dict) -> SafetyVerdict:
    """Block actions that would interact with secure fields."""
    if action in ("key_type", "type_text", "ax_type"):
        text = args.get("text", "")
        # Check for password-like patterns
        if any(keyword in text.lower() for keyword in ("password", "secret", "token", "credential")):
            return SafetyVerdict(False, "Action would enter sensitive credentials", "action_blocked_by_safety")
    return SafetyVerdict(True)


def destructive_action_rule(action: str, args: dict) -> SafetyVerdict:
    """Block destructive actions without explicit confirmation."""
    destructive = {"delete", "overwrite", "rm", "format", "wipe"}
    if action in destructive:
        return SafetyVerdict(False, "Destructive action requires explicit confirmation", "action_blocked_by_safety")
    return SafetyVerdict(True)


def payment_action_rule(action: str, args: dict) -> SafetyVerdict:
    """Block payment-related actions."""
    payment_actions = {"pay", "purchase", "charge", "transfer", "send_money"}
    if action in payment_actions:
        return SafetyVerdict(False, "Payment action requires explicit confirmation", "action_blocked_by_safety")
    return SafetyVerdict(True)


# Default policy with built-in rules
DEFAULT_POLICY = SafetyPolicy()
DEFAULT_POLICY.add_rule(denylist_rule)
DEFAULT_POLICY.add_rule(secure_field_rule)
DEFAULT_POLICY.add_rule(destructive_action_rule)
DEFAULT_POLICY.add_rule(payment_action_rule)


class SafetyGate:
    def __init__(self, policy: SafetyPolicy | None = None):
        self.policy = policy or DEFAULT_POLICY

    async def check_action(self, action: str, args: dict, session_id: str | None = None) -> SafetyVerdict:
        if not enabled():
            return SafetyVerdict(True)

        verdict = await self.policy.check(action, args)
        
        if not verdict.allowed:
            # Log audit row for blocked action
            try:
                await asyncio.to_thread(
                    audit.record,
                    f"safety_blocked_{action}",
                    args,
                    "high",
                    False,
                    0,
                    "desktop",
                    run_id=session_id,
                )
            except OSError:
                # A failed audit write must not turn a block into an allow
                # or mask the verdict; the block itself still stands.
                pass
        
        return verdict

    async def enforce(self, action: str, args: dict, session_id: str | None = None) -> None:
        verdict = await self.check_action(action, args, session_id)
        if not verdict.allowed:
            raise NativeError(verdict.code or "action_blocked_by_safety", verdict.reason)


# Global safety gate instance
_safety_gate: SafetyGate | None = None


def get_safety_gate() -> SafetyGate:
    global _safety_gate
    if _safety_gate is None:
        _safety_gate = SafetyGate()
    return _safety_gate


async def check_safety(action: str, args: dict, session_id: str | None = None) -> SafetyVerdict:
    return await get_safety_gate().check_action(action, args, session_id)


async def enforce_safety(action: str, args: dict, session_id: str | None = None) -> None:
    await get_safety_gate().enforce(action, args, session_id)


if __name__ == "__main__":
    async def main():
        gate = SafetyGate()
        # Test denylist
        verdict = await gate.check_action("key_type", {"bundle": "com.apple.Passwords", "text": "test"})
        print(f"Denylist: {verdict}")
        
        # Test secure field
        verdict = await gate.check_action("key_type", {"bundle": "com.apple.TextEdit", "text": "my password"})
        print(f"Secure field: {verdict}")
        
        # Test normal
        verdict = await gate.check_action("key_type", {"bundle": "com.apple.TextEdit", "text": "hello"})
        print(f"Normal: {verdict}")
    asyncio.run(main())
