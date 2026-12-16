import json
import unittest

import httpx

from app.live_session.core import FIXTURE_BUNDLE, Observation, SessionDenied, Window
from app.live_session.openai_provider import OpenAIPlanner


WINDOW = Window(FIXTURE_BUNDLE, 1, 1, "fixture")
FRAME = Observation(WINDOW, 1, True, b"\xff\xd8fixture\xff\xd9")


def response(action):
    return httpx.Response(200, json={"status": "completed", "output": [{
        "type": "message", "role": "assistant",
        "content": [{"type": "output_text", "text": json.dumps(action)}],
    }]})


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    def planner(self, handler):
        return OpenAIPlanner(model="fixture-vision", key=lambda: "test-key-1234", exact_text="Approved",
                             transport=httpx.MockTransport(handler))

    async def test_one_approved_synthetic_frame_and_structured_proposal(self):
        async def handler(request):
            self.assertEqual(str(request.url), "https://api.openai.com/v1/responses")
            self.assertEqual(request.headers["authorization"], "Bearer test-key-1234")
            body = json.loads(request.content)
            self.assertFalse(body["store"])
            self.assertEqual(body["input"][0]["content"][1]["type"], "input_image")
            self.assertNotIn("test-key", str(body))
            self.assertNotIn("tools", body)
            return response({"kind": "type_search"})
        proposal = await self.planner(handler).propose("Search fixture", FRAME)
        self.assertEqual(proposal.text, "Approved")

    async def test_unsafe_frame_never_reads_key_or_sends_request(self):
        def never():
            raise AssertionError("Unverified input read the key")

        planner = OpenAIPlanner(model="fixture-vision", key=never, exact_text="Approved")
        with self.assertRaisesRegex(SessionDenied, "frame_capture_blocked"):
            await planner.propose("test", Observation(WINDOW, 1, False, FRAME.jpeg))

    async def test_redirect_or_provider_error_never_leaks_provider_response(self):
        for code, expected in ((302, "provider_request_failed"), (401, "provider_auth_failed"),
                               (429, "provider_rate_limited")):
            seen = []
            async def handler(request):
                seen.append(str(request.url))
                return httpx.Response(code, headers={"Location": "https://example.org"},
                                      text="secret provider response")
            with self.assertRaisesRegex(SessionDenied, "^"+expected+"$"):
                await self.planner(handler).propose("test", FRAME)
            self.assertEqual(len(seen), 1)

    async def test_extra_fields_and_arbitrary_actions_are_rejected(self):
        for action in ({"kind": "type_search", "text": "extra"}, {"kind": "open_shell"}):
            async def handler(request):
                return response(action)
            with self.assertRaisesRegex(SessionDenied, "provider_invalid_response"):
                await self.planner(handler).propose("test", FRAME)


if __name__ == "__main__":
    unittest.main()
