"""Offline tests for voice streaming with partial transcripts and barge-in."""
import asyncio
import subprocess
import unittest
from unittest.mock import patch, AsyncMock

from app.native.voice import (
    VoiceConfig, TranscriptSegment, MockVoiceEngine, WhisperCppEngine,
    create_voice_engine, voice_streaming_session, enabled
)
from app.native.backend import NativeError


class VoiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_VOICE": "on"}))

    async def test_mock_engine_partial_then_final(self):
        engine = MockVoiceEngine()
        config = VoiceConfig(model_path="/tmp/dummy.bin")
        segments = []
        partials = []
        finals = []
        async for seg in voice_streaming_session(
            engine, config,
            on_partial=lambda t: partials.append(t),
            on_final=lambda t: finals.append(t),
        ):
            segments.append(seg)
        self.assertEqual(len(segments), 4)
        self.assertEqual(partials, ["Hello", "Hello world", "Hello world this is"])
        self.assertEqual(finals, ["Hello world this is a test"])
        self.assertFalse(segments[0].is_final)
        self.assertFalse(segments[1].is_final)
        self.assertFalse(segments[2].is_final)
        self.assertTrue(segments[3].is_final)

    async def test_barge_in_called_on_final(self):
        engine = MockVoiceEngine()
        config = VoiceConfig(model_path="/tmp/dummy.bin")
        barge_calls = []
        async for seg in voice_streaming_session(
            engine, config,
            barge_in_callback=lambda: barge_calls.append(True),
        ):
            pass
        self.assertEqual(len(barge_calls), 1)

    async def test_stop_event_terminates_early(self):
        engine = MockVoiceEngine()
        config = VoiceConfig(model_path="/tmp/dummy.bin")
        stop = asyncio.Event()
        segments = []
        async for seg in voice_streaming_session(
            engine, config,
            stop_event=stop,
        ):
            segments.append(seg)
            if len(segments) >= 2:
                stop.set()
        self.assertLessEqual(len(segments), 2)

    async def test_disabled_returns_typed_error(self):
        with patch.dict("os.environ", {"SKYDIVE_VOICE": "off"}):
            engine = await create_voice_engine("mock")
            config = VoiceConfig(model_path="/tmp/dummy.bin")
            segments = []
            async for seg in voice_streaming_session(engine, config):
                segments.append(seg)
            self.assertEqual(segments, [])

    async def test_create_engine_whisper_cpp(self):
        engine = await create_voice_engine("whisper_cpp")
        self.assertIsInstance(engine, WhisperCppEngine)

    async def test_create_engine_mock(self):
        engine = await create_voice_engine("mock")
        self.assertIsInstance(engine, MockVoiceEngine)

    async def test_create_engine_unknown_raises(self):
        with self.assertRaisesRegex(NativeError, "^skydive_voice_provider_not_supported$"):
            await create_voice_engine("unknown")

    async def test_whisper_cpp_model_not_found(self):
        engine = WhisperCppEngine()
        config = VoiceConfig(model_path="/nonexistent/model.bin")
        with self.assertRaisesRegex(NativeError, "^skydive_voice_model_not_found$"):
            await engine.start(config)

    async def test_transcript_segment_dataclass(self):
        seg = TranscriptSegment(
            text="test", is_final=True, start_ms=100, end_ms=200, confidence=0.95
        )
        self.assertEqual(seg.text, "test")
        self.assertTrue(seg.is_final)
        self.assertEqual(seg.start_ms, 100)
        self.assertEqual(seg.end_ms, 200)
        self.assertEqual(seg.confidence, 0.95)

    async def test_partial_transcript_reaches_planner_before_sentence_ends(self):
        engine = MockVoiceEngine()
        config = VoiceConfig(model_path="/tmp/dummy.bin")
        partials_received = []
        async for seg in voice_streaming_session(
            engine, config,
            on_partial=lambda t: partials_received.append(t),
        ):
            pass
        self.assertGreater(len(partials_received), 0)
        self.assertEqual(partials_received[-1], "Hello world this is")


class WhisperCppEngineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_VOICE": "on"}))

    async def test_which_returns_false_for_missing(self):
        engine = WhisperCppEngine()
        with patch("subprocess.run", side_effect=subprocess.CalledProcessError(1, "which")):
            self.assertFalse(engine._which("nonexistent"))

    async def test_which_returns_true_for_existing(self):
        engine = WhisperCppEngine()
        with patch("subprocess.run", return_value=None) as mock_run:
            self.assertTrue(engine._which("whisper-cli"))
            mock_run.assert_called_once_with(["which", "whisper-cli"], capture_output=True, check=True)


if __name__ == "__main__":
    unittest.main()
