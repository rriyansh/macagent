from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx

from .config import settings


class OllamaError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self) -> None:
        self._http = httpx.AsyncClient(base_url=settings.ollama_url, timeout=httpx.Timeout(10.0, read=300.0))

    def _options(self, num_predict: int | None = None) -> dict[str, Any]:
        return {
            "num_ctx": settings.num_ctx,
            "num_thread": settings.num_thread,
            "num_predict": num_predict or settings.num_predict,
            "temperature": 0.1,
            "top_p": 0.9,
            "repeat_penalty": 1.05,
        }

    async def chat_stream(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
    ) -> AsyncIterator[dict[str, Any]]:
        payload: dict[str, Any] = {
            "model": settings.model,
            "messages": messages,
            "stream": True,
            "keep_alive": settings.keep_alive,
            "options": self._options(),
        }
        if tools:
            payload["tools"] = tools
        try:
            async with self._http.stream("POST", "/api/chat", json=payload) as resp:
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
            raise OllamaError(f"Ollama is not reachable at {settings.ollama_url}") from exc

    async def complete(self, prompt: str, system: str, max_tokens: int = 300) -> str:
        payload = {
            "model": settings.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "stream": False,
            "keep_alive": settings.keep_alive,
            "options": self._options(max_tokens),
        }
        try:
            resp = await self._http.post("/api/chat", json=payload)
        except httpx.ConnectError as exc:
            raise OllamaError(f"Ollama is not reachable at {settings.ollama_url}") from exc
        if resp.status_code != 200:
            raise OllamaError(resp.text[:300])
        return (resp.json().get("message", {}).get("content") or "").strip()

    async def model_ready(self) -> bool:
        try:
            resp = await self._http.get("/api/tags", timeout=3.0)
            names = {m.get("name", "") for m in resp.json().get("models", [])}
        except (httpx.HTTPError, ValueError):
            return False
        return settings.model in names or f"{settings.model}:latest" in names


ollama = OllamaClient()
