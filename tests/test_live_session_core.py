import asyncio
from dataclasses import replace
import unittest

from app.live_session.core import Consent, FIXTURE_BUNDLE, Proposal, Session, SessionDenied, SessionStopped, Window
from app.live_session.demo import FakePlanner, FakeWindow, run


class SessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.target = Window(FIXTURE_BUNDLE, 3, 4, "instance")
        self.consent = Consent(self.target, "fake", allow_fixture_input=True, exact_text="Demo")
        self.window = FakeWindow(self.target)

    async def test_dry_fixture_observes_each_result_and_performs_no_native_input(self):
        result = await run()
        self.assertEqual(result["actions"], ("focus_search", "type_search", "done"))
        self.assertEqual(result["native_input_events"], 0)
        self.assertEqual(result["network_requests"], 0)

    async def test_only_approved_fixture_and_provider_can_receive_observation(self):
        class Remote(FakePlanner):
            remote = True

        for consent, planner, code in (
            (self.consent, Remote(), "provider_share_not_approved"),
            (replace(self.consent, provider="other"), FakePlanner(), "provider_share_not_approved"),
            (replace(self.consent, window=replace(self.target, bundle="com.apple.Passwords")),
             FakePlanner(), "fixture_window_required"),
        ):
            with self.assertRaisesRegex(SessionDenied, code):
                await Session(consent, self.window, planner).run("test")
        self.assertEqual(self.window.actions, [])

    async def test_changed_window_while_model_thinks_blocks_action(self):
        window = self.window
        class Stale(FakePlanner):
            async def propose(self, instruction, observation):
                window.revision += 1
                return Proposal("focus_search")

        with self.assertRaisesRegex(SessionDenied, "window_or_frame_changed"):
            await Session(self.consent, self.window, Stale()).run("test")
        self.assertEqual(self.window.actions, [])

    async def test_stop_drops_late_proposal(self):
        started = asyncio.Event()
        cancelled = asyncio.Event()
        class Slow(FakePlanner):
            async def propose(self, instruction, observation):
                started.set()
                try:
                    await asyncio.Future()
                finally:
                    cancelled.set()

        session = Session(self.consent, self.window, Slow())
        task = asyncio.create_task(session.run("test"))
        await asyncio.wait_for(started.wait(), 1)
        session.stop()
        with self.assertRaises(SessionStopped):
            await asyncio.wait_for(task, 1)
        self.assertTrue(cancelled.is_set())
        self.assertEqual(self.window.actions, [])

    async def test_model_cannot_type_unapproved_text_or_emit_arbitrary_action(self):
        class BadText(FakePlanner):
            async def propose(self, instruction, observation):
                if observation.revision == 1:
                    return Proposal("focus_search")
                return Proposal("type_search", "not approved")

        with self.assertRaisesRegex(SessionDenied, "proposal_outside_fixture_scope"):
            await Session(self.consent, self.window, BadText()).run("test")
        self.assertEqual(self.window.actions, ["focus_search"])
        class Deletion(FakePlanner):
            async def propose(self, instruction, observation):
                return Proposal("delete")
        self.window.actions.clear()
        with self.assertRaisesRegex(SessionDenied, "proposal_outside_fixture_scope"):
            await Session(self.consent, self.window, Deletion()).run("test")
        self.assertEqual(self.window.actions, [])

    async def test_unverified_frame_is_not_shared_even_when_provider_is_allowed(self):
        class Private(FakeWindow):
            async def observe(self, window):
                return replace(await super().observe(window), verified_public_fixture=False)
        class Remote(FakePlanner):
            remote = True
            async def propose(self, instruction, observation):
                raise AssertionError("Private pixels reached provider")

        with self.assertRaisesRegex(SessionDenied, "frame_capture_blocked"):
            await Session(replace(self.consent, share_screen=True), Private(self.target), Remote()).run("test")


if __name__ == "__main__":
    unittest.main()
