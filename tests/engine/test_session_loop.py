"""Real-time session loop: mocked e2e, stages once in order."""
import os
import unittest
from unittest import mock

from app.engine import overlay
from app.engine.session_controller import SessionController
from app.engine.session_loop import (
    CaptureLoop, Frame, OllamaPlanner, RealtimeSession, ResponsesPlanner,
    ToolCall, downscale_spec,
)

ENV = {"SKYDIVE_VOICE": "on", "SKYDIVE_GUIDE_ACT": "on",
       "SKYDIVE_OVERLAY": "on", "SKYDIVE_SAFETY_BLOCK": "on",
       "SKYDIVE_UNIFIED_STOP": "on"}


async def partials():
    yield "open the search"
    yield "open the search box please"


class SessionLoopTests(unittest.IsolatedAsyncioTestCase):
    async def test_e2e_stages_once_in_order_then_double_esc_stop(self):
        stages = []
        frames = [Frame(b"\xff\xd8frame1", 2560, 1440)]
        async def source():
            stages.append("capture")
            return frames[0]
        async def dispatch(action, args):
            stages.append("dispatch_action")
            return "done"
        class Planner:
            async def plan(self, text, frame):
                stages.append("planner")
                assert text == "open the search"  # partial, pre-sentence-end
                assert (frame.width, frame.height, frame.quality) == (1280, 720, 60)
                return ToolCall("mouse_click", {"x": 5, "y": 5},
                                overlay.create_circle(5, 5, 10))
        controller = SessionController("loop", dispatch)
        sent = []
        controller.overlay.renderer = overlay.OverlayRenderer(sender=sent.append)
        session = RealtimeSession(
            controller, CaptureLoop(source, fps=5), Planner(),
            voice_partials=partials(),
            audit=lambda action, ok: stages.append("audit_row"))
        controller.start_session()
        with mock.patch.dict(os.environ, ENV):
            result = await session.run_cycle(approved=True)
            self.assertEqual(result, "done")
            self.assertEqual(session.events,
                             ["frame", "partial_transcript", "plan",
                              "dispatch", "overlay", "audit"])
            self.assertIn("safety_ok:mouse_click", controller.events)
            self.assertEqual(sent[0]["cmd"], "draw")
            # Double Esc within 1s stops exactly once.
            class Key:
                name = "esc"
            session.esc_listener.on_press(Key())
            session.esc_listener.on_press(Key())
        self.assertEqual(session.events.count("stop"), 1)
        self.assertFalse(controller.running)
        self.assertEqual(stages.count("dispatch_action"), 1)
        self.assertEqual(stages.count("audit_row"), 1)

    async def test_capture_change_gated_and_disconnect_stops(self):
        frames = [Frame(b"same", 800, 600), Frame(b"same", 800, 600),
                  Frame(b"diff", 800, 600)]
        async def source():
            return frames.pop(0)
        loop = CaptureLoop(source, fps=99)  # clamped to 5
        self.assertEqual(loop.fps, 5.0)
        self.assertEqual((await loop.next_frame()).jpeg, b"same")
        self.assertEqual((await loop.next_frame()).jpeg, b"diff")
        loop.disconnect()
        self.assertIsNone(await loop.next_frame())
        self.assertEqual(downscale_spec(640, 480), (640, 480))

    async def test_planner_transports_responses_vs_ollama(self):
        seen = []
        async def transport(url, payload, headers):
            seen.append((url, payload))
            return ['{"action": "mouse_click", "args": {"x": 1}}']
        frame = Frame(b"x", 100, 100)
        tool = await ResponsesPlanner("gpt-x", "k", transport).plan("hi", frame)
        self.assertEqual(tool.action, "mouse_click")
        self.assertTrue(seen[-1][0].endswith("/responses"))
        self.assertTrue(seen[-1][1]["stream"])
        await OllamaPlanner("qwen", transport).plan("hi", frame)
        self.assertTrue(seen[-1][0].endswith("/api/chat"))
        self.assertIn("tools", seen[-1][1])


if __name__ == "__main__":
    unittest.main()
