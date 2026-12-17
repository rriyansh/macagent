from __future__ import annotations

import json
import re
from typing import Any, AsyncIterator

import httpx

from .config import settings
from .engine.model_speed import apply_tier_to_request


class OllamaError(RuntimeError):
    pass


INTENT_KEYWORDS = {
    "reasoning": [
        "summarize", "summary", "plan", "explain", "analyze", "compare", "review",
        "write", "draft", "compose", "create", "design", "architect", "reason",
        "think about", "evaluate", "critique", "translate", "rewrite",
        "step by step", "walk through", "break down", "outline", "strategy",
    ],
    "fast": [
        "open", "launch", "quit", "close", "focus", "battery", "volume", "brightness",
        "clipboard", "screenshot", "list apps", "running apps", "system info",
        "toggle", "set", "get", "read", "status", "now playing", "play", "pause",
        "next", "previous", "lock", "sleep", "wifi", "bluetooth", "dark mode",
    ],
}


# Context bucket snapping: eliminates KV thrashing from changing context lengths.
_CTX_BUCKETS = [512, 768, 1024, 1536, 2048, 3072, 4096, 6144, 8192]


def snap_ctx_bucket(requested: int) -> int:
    """Round requested context to nearest bucket size (avoids Metal buffer reallocation)."""
    for b in _CTX_BUCKETS:
        if requested <= b:
            return b
    return _CTX_BUCKETS[-1]


def classify_intent(message: str) -> str:
    """Classify a user message as 'fast' or 'reasoning' based on keywords."""
    low = message.lower()
    fast_hits = sum(1 for kw in INTENT_KEYWORDS["fast"] if kw in low)
    reasoning_hits = sum(1 for kw in INTENT_KEYWORDS["reasoning"] if kw in low)
    if reasoning_hits > fast_hits:
        return "reasoning"
    return "fast"


class OllamaClient:
    def __init__(self) -> None:
        self._http = httpx.AsyncClient(
            base_url=settings.ollama_base_url, timeout=httpx.Timeout(10.0, read=300.0), trust_env=False
        )
        self._native = True

    def tier_request(self, base_max_tokens: int) -> dict[str, Any]:
        # S9: read current tier per request; flag off -> Default (unchanged).
        return apply_tier_to_request(300.0, base_max_tokens)

    def generation_options(self, num_predict: int | None = None) -> dict[str, Any]:
        ctx = snap_ctx_bucket(settings.num_ctx)
        return {
            "num_ctx": ctx,
            "num_thread": settings.num_thread,
            "num_predict": num_predict or settings.num_predict,
            "temperature": settings.ollama_temperature,
            "top_p": 0.9,
            "repeat_penalty": 1.05,
            "num_batch": settings.ollama_num_batch,
            "num_keep": settings.ollama_num_keep,
        }

    def keep_alive(self) -> str | int:
        value = settings.ollama_keep_alive
        return int(value) if re.fullmatch(r"[+-]?\d+", value) else value

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        model = model or settings.model
        tier = self.tier_request(settings.num_predict)
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "keep_alive": self.keep_alive(),
            "options": self.generation_options(tier["max_tokens"]),
        }
        if not tier["reasoning_enabled"]:
            payload["think"] = False  # disable reasoning token budget
        if tools:
            payload["tools"] = tools
        try:
            async with self._http.stream("POST", "/api/chat", json=payload,
                                         timeout=httpx.Timeout(10.0, read=tier["timeout_s"])) as resp:
                if resp.status_code != 200:
                    raise OllamaError((await resp.aread()).decode(errors="replace")[:300])
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        raise OllamaError(str(data["error"]))
                    yield data
        except httpx.ConnectError as exc:
            raise OllamaError(f"Ollama is not reachable at {settings.ollama_base_url}") from exc

    async def complete(
        self, prompt: str, system: str, max_tokens: int = 300, model: str | None = None
    ) -> str:
        model = model or settings.model
        tier = self.tier_request(max_tokens)
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "keep_alive": self.keep_alive(),
            "options": self.generation_options(tier["max_tokens"]),
        }
        if not tier["reasoning_enabled"]:
            payload["think"] = False
        try:
            resp = await self._http.post("/api/chat", json=payload,
                                         timeout=httpx.Timeout(10.0, read=tier["timeout_s"]))
        except httpx.ConnectError as exc:
            raise OllamaError(f"Ollama is not reachable at {settings.ollama_base_url}") from exc
        if resp.status_code != 200:
            raise OllamaError(resp.text[:300])
        return (resp.json().get("message", {}).get("content") or "").strip()

    async def model_ready(self, model: str | None = None) -> bool:
        model = model or settings.model
        try:
            resp = await self._http.get("/api/tags", timeout=3.0)
            names = {m.get("name", "") for m in resp.json().get("models", [])}
        except (httpx.HTTPError, ValueError):
            return False
        return model in names or f"{model}:latest" in names

    async def route_and_stream(
        self, messages: list[dict[str, Any]], user_message: str,
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Route to fast or reasoning model based on intent classification."""
        intent = classify_intent(user_message)
        model = settings.ollama_reasoning_model if intent == "reasoning" else settings.ollama_fast_model
        # An installed chat-only fallback is not a substitute for the tool route.
        if not await self.model_ready(model):
            if tools:
                raise OllamaError("The configured tool model is unavailable. Run the local model readiness check.")
            model = settings.ollama_fallback_model
        async for chunk in self.chat_stream(messages, tools, model=model):
            yield chunk


ollama = OllamaClient()
