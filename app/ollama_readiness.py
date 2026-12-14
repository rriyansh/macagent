"""Bounded desktop-only checks and startup warm-up of the local fast model."""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from time import perf_counter
from urllib.parse import urlsplit

import httpx

from .config import settings
from .llm import ollama

WARM_LIMIT_MS = 2000
MAX_LOCAL_RESPONSE = 256 * 1024


@dataclass(frozen=True)
class WarmResult:
    status: str
    latency_ms: float | None = None


def _local_origin() -> str | None:
    try:
        url = urlsplit(settings.ollama_base_url)
        if (
            url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or url.path not in {"", "/"} or url.username is not None
            or url.password is not None or url.query or url.fragment
        ):
            return None
        host = "[::1]" if url.hostname == "::1" else "127.0.0.1"
        return f"http://{host}:{url.port or 80}"
    except ValueError:
        return None


async def _json(client: httpx.AsyncClient, method: str, route: str, **options):
    async with client.stream(method, route, **options) as response:
        response.raise_for_status()
        data = bytearray()
        async for part in response.aiter_bytes(chunk_size=8192):
            if len(data) + len(part) > MAX_LOCAL_RESPONSE:
                raise ValueError("Ollama response exceeds the local readiness limit")
            data.extend(part)
    payload = json.loads(data)
    if not isinstance(payload, dict) or "error" in payload:
        raise ValueError("Unexpected Ollama response")
    return payload


def _model_names(payload: dict) -> set[str]:
    models = payload.get("models")
    if not isinstance(models, list):
        raise ValueError("Ollama did not return a model list")
    return {
        name for item in models
        if isinstance(item, dict) and not item.get("remote_host") and not item.get("remote_model")
        if isinstance(name := (item.get("name") or item.get("model")), str)
        and not name.casefold().endswith(("-cloud", ":cloud"))
    }


async def _tags(client: httpx.AsyncClient) -> set[str]:
    return _model_names(await _json(client, "GET", "/api/tags"))


def _installed(model: str, tags: set[str]) -> bool:
    return model in tags or (":" not in model.rsplit("/", 1)[-1] and f"{model}:latest" in tags)


def _client(origin: str, timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=origin, timeout=timeout, trust_env=False, follow_redirects=False,
        headers={"Accept-Encoding": "identity"},
    )


async def local_model_status() -> tuple[bool, dict[str, bool]]:
    models = dict.fromkeys((settings.model, settings.ollama_fast_model, settings.ollama_reasoning_model), False)
    origin = _local_origin()
    if origin:
        try:
            async with asyncio.timeout(3), _client(origin, 3) as client:
                tags = await _tags(client)
            return True, {model: _installed(model, tags) for model in models}
        except (httpx.HTTPError, ValueError, TimeoutError):
            pass
    return False, models


async def fast_model_loaded() -> bool | None:
    """Check current residency without loading a model or spending tokens."""
    origin = _local_origin()
    if origin:
        try:
            async with asyncio.timeout(2), _client(origin, 2) as client:
                current = _model_names(await _json(client, "GET", "/api/ps"))
            return _installed(settings.ollama_fast_model, current)
        except (httpx.HTTPError, ValueError, TimeoutError):
            pass
    return None


async def warm_fast_model() -> WarmResult:
    return await warm_model(settings.ollama_fast_model)


async def warm_model(model: str) -> WarmResult:
    origin = _local_origin()
    if not origin:
        return WarmResult("skipped_non_loopback")
    keep_alive = ollama.keep_alive()
    if keep_alive == 0 or keep_alive in {"0s", "0m", "0h"}:
        return WarmResult("disabled_keep_alive")
    try:
        async with asyncio.timeout(30), _client(origin, 30) as client:
            if not _installed(model, await _tags(client)):
                return WarmResult("model_missing")
            payload = {
                "model": model, "stream": False, "keep_alive": keep_alive,
                "options": ollama.generation_options(1),
            }
            loaded = await _json(client, "POST", "/api/generate", json={**payload, "prompt": ""})
            if loaded.get("done") is not True:
                return WarmResult("failed")
            started = perf_counter()
            reply = await _json(client, "POST", "/api/generate", json={
                **payload, "prompt": "Reply with OK.", "think": False,
            })
            latency_ms = (perf_counter() - started) * 1000
            if reply.get("done") is not True or not isinstance(reply.get("eval_count"), int) or reply["eval_count"] < 1:
                return WarmResult("failed")
            return WarmResult("ready" if latency_ms < WARM_LIMIT_MS else "slow", round(latency_ms, 1))
    except (TimeoutError, httpx.TimeoutException):
        return WarmResult("timeout")
    except (httpx.HTTPError, ValueError):
        return WarmResult("failed")
