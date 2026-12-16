"""Offline tests with injected transcript and planner fixtures."""

import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from app.live_session.live_voice import (
    MAX_INPUT_CHARS,
    MAX_TRANSCRIPT_EVENTS,
    InputMode,
    LiveInputSession,
    Transcript,
)


async def transcript(*events):
    for event in events:
        yield event
        await asyncio.sleep(0)


class LiveVoiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_voice_default_off_and_text_available(self):
        planner = AsyncMock(return_value="proposal")
        with patch.dict("os.environ", {}, clear=True):
            session = LiveInputSession(planner)
        with self.assertRaisesRegex(RuntimeError, "disabled"):
            session.select(InputMode.VOICE)
        session.submit_text("synthetic text")
        await asyncio.sleep(0)
        self.assertEqual(session.take_proposal(session.state.generation), "proposal")

    async def test_partial_barge_in_and_final_only_planning(self):
        waiting = asyncio.Event()
        cancelled = asyncio.Event()
        calls = []

        async def planner(value):
            calls.append(value)
            if value == "old":
                waiting.set()
                try:
                    await asyncio.sleep(99)
                except asyncio.CancelledError:
                    cancelled.set()
                    return "stale"
            return "new proposal"

        session = LiveInputSession(planner, voice_enabled=True)
        session.select(InputMode.VOICE)
        states = []

        async def stream():
            yield Transcript("old", final=True)
            await waiting.wait()
            states.append(session.state.generation)
            yield Transcript("new hyp")
            await cancelled.wait()
            self.assertEqual(session.state.status, "listening")
            with self.assertRaisesRegex(RuntimeError, "No current"):
                session.take_proposal(states[0])
            yield Transcript("final synthetic", final=True)
            await asyncio.sleep(0)

        await session.consume_voice(stream())
        self.assertEqual(calls, ["old", "final synthetic"])
        self.assertEqual(session.take_proposal(session.state.generation), "new proposal")
        with self.assertRaisesRegex(RuntimeError, "No current"):
            session.take_proposal(session.state.generation)

    async def test_old_voice_stream_cannot_invalidate_text_after_switch(self):
        planner = AsyncMock(return_value="text result")
        session = LiveInputSession(planner, voice_enabled=True)
        session.select(InputMode.VOICE)
        next_event = asyncio.Event()

        async def stream():
            yield Transcript("partial")
            await next_event.wait()
            yield Transcript("stale voice", final=True)

        consuming = asyncio.create_task(session.consume_voice(stream()))
        await asyncio.sleep(0)
        session.select(InputMode.TEXT)
        session.submit_text("replacement")
        next_event.set()
        await consuming
        planner.assert_awaited_once_with("replacement")
        self.assertEqual(session.take_proposal(session.state.generation), "text result")

    async def test_stop_invalidates_result(self):
        session = LiveInputSession(AsyncMock(return_value="proposal"))
        session.submit_text("synthetic")
        await asyncio.sleep(0)
        generation = session.state.generation
        session.stop()
        self.assertEqual(session.state.status, "stopped")
        with self.assertRaisesRegex(RuntimeError, "No current"):
            session.take_proposal(generation)

    async def test_limits_and_redaction(self):
        planner = AsyncMock()
        session = LiveInputSession(planner, voice_enabled=True)
        with self.assertRaisesRegex(ValueError, "1 to 1024"):
            session.submit_text("x" * (MAX_INPUT_CHARS + 1))
        session.select(InputMode.VOICE)
        await session.consume_voice(transcript(*([Transcript("private synthetic")] * (MAX_TRANSCRIPT_EVENTS + 1))))
        self.assertEqual(session.state.status, "transcript_limit")
        self.assertNotIn("private synthetic", repr(Transcript("private synthetic")))
        planner.assert_not_awaited()

    async def test_provider_failure_does_not_expose_message(self):
        session = LiveInputSession(AsyncMock(side_effect=ValueError("sensitive input")))
        session.submit_text("synthetic")
        await asyncio.sleep(0)
        self.assertEqual(session.state.status, "planner_failed")
        self.assertNotIn("sensitive input", repr(session.state))
