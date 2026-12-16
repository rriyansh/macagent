"""Optional free-tier vision proposal path for synthetic FixtureApp only."""
from __future__ import annotations

import base64
from collections.abc import Callable
import json
import re

import httpx

from .core import FIXTURE_BUNDLE, Observation, Proposal, SessionDenied
from .openai_provider import ACTIONS, INSTRUCTIONS

MODEL = "gemini-3.1-flash-lite"
ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"


class GeminiPlanner:
    name = "gemini"
    remote = True

    def __init__(self, *, key: Callable[[], str], exact_text: str,
                 transport: httpx.AsyncBaseTransport | None = None):
        if not 0 < len(exact_text) <= 80 or not exact_text.isprintable():
            raise SessionDenied("fixture_text_invalid")
        self._key, self._text, self._transport = key, exact_text, transport

    async def propose(self, instruction: str, observation: Observation) -> Proposal:
        if (observation.window.bundle != FIXTURE_BUNDLE or observation.verified_public_fixture is not True
                or not 4 <= len(observation.jpeg) <= 300_000
                or not observation.jpeg.startswith(b"\xff\xd8") or not observation.jpeg.endswith(b"\xff\xd9")
                or not 0 < len(instruction.strip()) <= 1000):
            raise SessionDenied("frame_capture_blocked")
        try:
            key = self._key()
        except Exception:
            raise SessionDenied("provider_key_unavailable") from None
        if not isinstance(key, str) or re.fullmatch(r"[A-Za-z0-9_-]{8,256}", key) is None:
            raise SessionDenied("provider_key_unavailable")
        body = {
            "systemInstruction": {"parts": [{"text": INSTRUCTIONS}]},
            "contents": [{"role": "user", "parts": [{"text": instruction},
                {"inlineData": {"mimeType": "image/jpeg",
                                "data": base64.b64encode(observation.jpeg).decode("ascii")}},
            ]}],
            "generationConfig": {"candidateCount": 1, "maxOutputTokens": 384,
                                 "responseMimeType": "application/json",
                                 "responseSchema": {"type": "OBJECT",
                                     "properties": {"kind": {"type": "STRING", "enum": list(ACTIONS)}},
                                     "required": ["kind"]}},
        }
        try:
            async with httpx.AsyncClient(timeout=12, trust_env=False, follow_redirects=False,
                                         transport=self._transport) as client:
                async with client.stream("POST", ENDPOINT, headers={"x-goog-api-key": key},
                                         json=body) as resp:
                    if resp.status_code != 200:
                        code = {401: "provider_auth_failed", 403: "provider_auth_failed",
                                429: "provider_rate_limited"}.get(resp.status_code, "provider_request_failed")
                        raise SessionDenied(code)
                    payload = bytearray()
                    async for chunk in resp.aiter_bytes():
                        if len(payload) + len(chunk) > 64_000:
                            raise SessionDenied("provider_invalid_response")
                        payload.extend(chunk)
        except (httpx.HTTPError, OSError):
            raise SessionDenied("provider_unreachable") from None
        try:
            candidate, = json.loads(payload)["candidates"]
            if candidate["finishReason"] != "STOP" or candidate["content"]["role"] != "model":
                raise ValueError()
            part, = [p for p in candidate["content"]["parts"] if p.get("thought") is not True]
            if set(part) != {"text"} or not isinstance(part["text"], str) or len(part["text"]) > 200:
                raise ValueError()
            action = json.loads(part["text"])
            if set(action) != {"kind"} or action["kind"] not in ACTIONS:
                raise ValueError()
        except (KeyError, ValueError, TypeError, AttributeError):
            raise SessionDenied("provider_invalid_response") from None
        kind = action["kind"]
        return Proposal(kind, self._text if kind == "type_search" else "")
