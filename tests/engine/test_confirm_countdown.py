"""Tests for confirmation countdown."""
import asyncio
import os
import unittest
from unittest.mock import patch

from app.engine.confirm_countdown import (
    enabled, ConfirmationCountdown, CountdownRegistry,
    is_dangerous_action, run_with_countdown, CountdownAction, DANGEROUS_ACTIONS
)
from app.native.backend import NativeError


class CountdownEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_CONFIRM_COUNTDOWN": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_CONFIRM_COUNTDOWN": "off"}):
            self.assertFalse(enabled())


class DangerousActionsTests(unittest.TestCase):
    def test_all_dangerous_actions_defined(self):
        expected = {"send", "post", "pay", "delete", "overwrite", "submit", "credentials"}
        self.assertEqual(DANGEROUS_ACTIONS, expected)

    def test_is_dangerous_action(self):
        for action in DANGEROUS_ACTIONS:
            self.assertTrue(is_dangerous_action(action))
        self.assertFalse(is_dangerous_action("read"))
        self.assertFalse(is_dangerous_action("list"))
        self.assertFalse(is_dangerous_action("safe_action"))


class ConfirmationCountdownTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_CONFIRM_COUNTDOWN": "on"}))
        CountdownRegistry._countdowns.clear()

    async def test_non_dangerous_action_proceeds_immediately(self):
        countdown = ConfirmationCountdown()
        confirmed = []

        async def on_confirm():
            confirmed.append(True)

        result = await countdown.start("read", on_confirm, lambda: None)
        self.assertTrue(result)
        self.assertTrue(confirmed)

    async def test_dangerous_action_starts_countdown(self):
        countdown = ConfirmationCountdown(2.0)
        confirmed = []

        async def on_confirm():
            confirmed.append(True)

        result = await countdown.start("delete", on_confirm, lambda: None)
        self.assertFalse(result)  # Waiting for countdown
        self.assertTrue(countdown.is_active())
        self.assertGreater(countdown.get_remaining(), 0)

    async def test_countdown_completes_and_confirms(self):
        countdown = ConfirmationCountdown(0.1)
        confirmed = []

        async def on_confirm():
            confirmed.append(True)

        result = await countdown.start("delete", on_confirm, lambda: None)
        self.assertFalse(result)
        await asyncio.sleep(0.2)
        self.assertFalse(countdown.is_active())
        self.assertTrue(confirmed)

    async def test_cancel_during_countdown(self):
        countdown = ConfirmationCountdown(2.0)
        cancelled = []

        async def on_confirm():
            pass

        async def on_cancel():
            cancelled.append(True)

        await countdown.start("delete", on_confirm, on_cancel)
        self.assertTrue(countdown.is_active())
        await countdown.cancel()
        self.assertFalse(countdown.is_active())
        self.assertTrue(cancelled)

    async def test_confirm_now_skips_remaining(self):
        countdown = ConfirmationCountdown(2.0)
        confirmed = []

        async def on_confirm():
            confirmed.append(True)

        await countdown.start("delete", on_confirm, lambda: None)
        self.assertTrue(countdown.is_active())
        await countdown.confirm_now()
        self.assertFalse(countdown.is_active())
        self.assertTrue(confirmed)

    async def test_get_remaining_decreases(self):
        countdown = ConfirmationCountdown(2.0)
        await countdown.start("delete", lambda: None, lambda: None)
        remaining1 = countdown.get_remaining()
        await asyncio.sleep(0.1)
        remaining2 = countdown.get_remaining()
        self.assertLess(remaining2, remaining1)

    async def test_state_tracking(self):
        countdown = ConfirmationCountdown(2.0)
        state = countdown.get_state()
        self.assertFalse(state.active)
        self.assertIsNone(state.action)

        await countdown.start("delete", lambda: None, lambda: None)
        state = countdown.get_state()
        self.assertTrue(state.active)
        self.assertEqual(state.action, "delete")
        self.assertIsNotNone(state.started_at)

    async def test_registry_get_or_create(self):
        cd1 = await CountdownRegistry.get("session-1")
        cd2 = await CountdownRegistry.get("session-1")
        self.assertIs(cd1, cd2)

    async def test_registry_remove(self):
        await CountdownRegistry.get("session-1")
        await CountdownRegistry.remove("session-1")
        cd = await CountdownRegistry.get("session-1")
        self.assertFalse(cd.is_active())


class RunWithCountdownTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_CONFIRM_COUNTDOWN": "on"}))
        CountdownRegistry._countdowns.clear()

    async def test_non_dangerous_executes_immediately(self):
        executed = []

        async def action():
            executed.append(True)

        result = await run_with_countdown("session-1", "read", action)
        self.assertTrue(result)
        self.assertTrue(executed)

    async def test_dangerous_waits_for_countdown(self):
        executed = []

        async def action():
            executed.append(True)

        result = await run_with_countdown("session-1", "delete", action)
        # Now waits for countdown to complete
        self.assertTrue(result)
        self.assertTrue(executed)

    async def test_dangerous_completes_after_countdown(self):
        executed = []

        async def action():
            executed.append(True)

        result = await run_with_countdown("session-1", "delete", action)
        self.assertTrue(result)
        self.assertTrue(executed)

    async def test_cancel_with_default_on_cancel(self):
        # Regression: the default on_cancel was a sync lambda that
        # cancel() awaited, raising TypeError on every such cancel.
        countdown = await CountdownRegistry.get("session-1")
        countdown.duration = 30.0
        executed = []

        async def action():
            executed.append(True)

        run = asyncio.create_task(
            run_with_countdown("session-1", "delete", action))
        await asyncio.sleep(0.05)
        self.assertTrue(await countdown.cancel())
        self.assertFalse(await asyncio.wait_for(run, 2.0))
        self.assertEqual(executed, [])

    async def test_confirm_callback_may_reenter(self):
        # Regression: callbacks were awaited under the countdown lock,
        # so a callback touching the countdown deadlocked.
        countdown = ConfirmationCountdown(30.0)
        seen = []

        async def on_confirm():
            seen.append(await countdown.cancel())

        async def on_cancel():
            seen.append("cancelled")

        await countdown.start("delete", on_confirm, on_cancel)
        self.assertTrue(await asyncio.wait_for(countdown.confirm_now(), 2.0))
        self.assertEqual(seen, [False])

    async def test_disabled_executes_immediately(self):
        with patch.dict("os.environ", {"SKYDIVE_CONFIRM_COUNTDOWN": "off"}):
            executed = []

            async def action():
                executed.append(True)

            result = await run_with_countdown("session-1", "delete", action)
            self.assertTrue(result)
            self.assertTrue(executed)


class CountdownActionEnumTests(unittest.TestCase):
    def test_enum_values(self):
        self.assertEqual(CountdownAction.SEND.value, "send")
        self.assertEqual(CountdownAction.POST.value, "post")
        self.assertEqual(CountdownAction.PAY.value, "pay")
        self.assertEqual(CountdownAction.DELETE.value, "delete")
        self.assertEqual(CountdownAction.OVERWRITE.value, "overwrite")
        self.assertEqual(CountdownAction.SUBMIT.value, "submit")
        self.assertEqual(CountdownAction.CREDENTIALS.value, "credentials")


if __name__ == "__main__":
    unittest.main()
