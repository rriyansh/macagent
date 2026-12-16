import json
import unittest

import httpx

from app.live_session.core import FIXTURE_BUNDLE, Observation, SessionDenied, Window
from app.live_session.gemini_provider import ENDPOINT, GeminiPlanner

TARGET = Window(FIXTURE_BUNDLE, 10, 20, "fixture")
FRAME = Observation(TARGET, 1, True, b"\xff\xd8test\xff\xd9")


class GeminiTests(unittest.IsolatedAsyncioTestCase):
    def planner(self, handler):
        return GeminiPlanner(key=lambda: "fake-google-key-123", exact_text="Only local text",
                             transport=httpx.MockTransport(handler))

    async def test_uses_header_and_fixed_endpoint_with_no_tools(self):
        async def handle(request):
            self.assertEqual(str(request.url), ENDPOINT)
            self.assertEqual(request.headers["x-goog-api-key"], "fake-google-key-123")
            self.assertNotIn(b"fake-google-key", request.content)
            body = json.loads(request.content)
            self.assertNotIn("tools", body)
            self.assertEqual(body["contents"][0]["parts"][1]["inlineData"]["mimeType"], "image/jpeg")
            return httpx.Response(200, json={"candidates": [{
                "finishReason": "STOP", "content": {"role": "model", "parts": [{"text": '{"kind":"type_search"}'}]},
            }]})

        result = await self.planner(handle).propose("Use the test field", FRAME)
        self.assertEqual((result.kind, result.text), ("type_search", "Only local text"))

    async def test_rate_limit_never_retries_or_falls_back(self):
        seen = []
        async def handle(request):
            seen.append(str(request.url))
            return httpx.Response(429, text="redacted response")
        with self.assertRaisesRegex(SessionDenied, "^provider_rate_limited$"):
            await self.planner(handle).propose("test", FRAME)
        self.assertEqual(seen, [ENDPOINT])

    async def test_non_fixture_never_reaches_transport(self):
        async def handle(request):
            raise AssertionError("Non-fixture reached external service")
        with self.assertRaisesRegex(SessionDenied, "^frame_capture_blocked$"):
            await self.planner(handle).propose("test", Observation(TARGET, 1, False, FRAME.jpeg))

    async def test_refusal_and_action_outside_schema_fail_closed(self):
        for reason, answer in [("SAFETY", '{"kind":"done"}'), ("STOP", '{"kind":"delete"}')]:
            async def handle(request):
                return httpx.Response(200, json={"candidates": [{
                    "finishReason": reason, "content": {"role": "model", "parts": [{"text": answer}]},
                }]})
            with self.subTest(reason=reason, answer=answer):
                with self.assertRaisesRegex(SessionDenied, "^provider_invalid_response$"):
                    await self.planner(handle).propose("test", FRAME)


if __name__ == "__main__":
    unittest.main()
