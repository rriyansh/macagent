import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock

import httpx
import pytest

from app import llm, main, ollama_readiness as readiness


def local_fixture(monkeypatch, responses, clock=()):
    config = replace(
        llm.settings, ollama_base_url="http://localhost:11434", model="qwen3:4b",
        ollama_fast_model="qwen3:4b", ollama_reasoning_model="qwen3:8b",
        ollama_keep_alive="-1", ollama_num_batch=256, ollama_num_keep=120,
    )
    monkeypatch.setattr(llm, "settings", config)
    monkeypatch.setattr(readiness, "settings", config)
    ticks = iter(clock)
    monkeypatch.setattr(readiness, "perf_counter", lambda: next(ticks))
    captured = []
    responses = iter(responses)

    def mock(request):
        assert request.url.host == "127.0.0.1"
        assert request.url.port == 11434
        captured.append(request)
        response = next(responses)
        if isinstance(response, Exception):
            raise response
        return response

    def client(origin, timeout):
        return httpx.AsyncClient(
            base_url=origin, timeout=timeout, trust_env=False,
            follow_redirects=False, transport=httpx.MockTransport(mock),
        )

    monkeypatch.setattr(readiness, "_client", client)
    return captured


@pytest.mark.parametrize(("duration", "state", "ms"), [(1.4, "ready", 1400), (2, "slow", 2000)])
def test_warm_uses_one_installed_fast_tag_and_measures_second_probe(monkeypatch, duration, state, ms):
    requests = local_fixture(monkeypatch, [
        httpx.Response(200, json={"models": [{"name": "qwen3:4b"}, {"name": "qwen3:8b"}]}),
        httpx.Response(200, json={"done": True, "done_reason": "load"}),
        httpx.Response(200, json={"done": True, "eval_count": 1, "response": "OK"}),
    ], clock=(0, duration))
    result = asyncio.run(readiness.warm_fast_model())
    assert result == readiness.WarmResult(state, ms)
    assert [req.url.path for req in requests] == ["/api/tags", "/api/generate", "/api/generate"]
    import json
    preload, probe = (json.loads(req.content) for req in requests[1:])
    assert preload["prompt"] == "" and probe["prompt"] and probe["think"] is False
    for body in (preload, probe):
        assert body["model"] == "qwen3:4b" and body["stream"] is False and body["keep_alive"] == -1
        assert body["options"]["num_predict"] == 1
        assert body["options"]["num_batch"] == 256 and body["options"]["num_keep"] == 120
        assert not ({"flash_attn", "model", "keep_alive"} & body["options"].keys())
        assert "tools" not in body


def test_missing_tag_and_remote_server_never_trigger_a_load(monkeypatch):
    requests = local_fixture(monkeypatch, [httpx.Response(200, json={"models": [{"name": "qwen3:8b"}]})])
    assert asyncio.run(readiness.warm_fast_model()) == readiness.WarmResult("model_missing")
    assert len(requests) == 1
    monkeypatch.setattr(readiness, "settings", replace(readiness.settings, ollama_base_url="http://example.invalid"))
    assert asyncio.run(readiness.warm_fast_model()) == readiness.WarmResult("skipped_non_loopback")
    assert asyncio.run(readiness.local_model_status()) == (False, {"qwen3:4b": False, "qwen3:8b": False})
    assert len(requests) == 1


def test_zero_keep_alive_never_preloads(monkeypatch):
    requests = local_fixture(monkeypatch, [])
    monkeypatch.setattr(llm, "settings", replace(llm.settings, ollama_keep_alive="0"))
    assert asyncio.run(readiness.warm_fast_model()) == readiness.WarmResult("disabled_keep_alive")
    assert requests == []


def test_status_reports_exact_installed_tag(monkeypatch):
    local_fixture(monkeypatch, [httpx.Response(200, json={"models": [{"model": "qwen3:4b"}, {"name": "qwen3:8b:latest"}]})])
    assert asyncio.run(readiness.local_model_status()) == (True, {"qwen3:4b": True, "qwen3:8b": False})


def test_probe_timeout_does_not_report_success(monkeypatch):
    local_fixture(monkeypatch, [httpx.ReadTimeout("local fixture sleeping")])
    assert asyncio.run(readiness.warm_fast_model()) == readiness.WarmResult("timeout")


def test_startup_does_not_wait_for_the_probe_and_cancels_it_on_shutdown(monkeypatch):
    monkeypatch.setattr(main, "settings", replace(main.settings, token="test-only-token-1234", enable_mcp=False))
    monkeypatch.setattr(main.BROWSER, "close", AsyncMock())

    async def run():
        entered = asyncio.Event()
        cancelled = asyncio.Event()

        async def block():
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        monkeypatch.setattr(main, "warm_fast_model", block)
        await asyncio.wait_for(main._startup(), 1)
        await asyncio.wait_for(entered.wait(), 1)
        assert main._warm_result.status == "warming"
        assert await main.health() == {"ok": True}
        await asyncio.wait_for(main._shutdown(), 1)
        assert cancelled.is_set() and main._warm_result.status == "cancelled"

    asyncio.run(run())


def test_readiness_preserves_basic_checks_and_reports_slow(monkeypatch):
    monkeypatch.setattr(main, "local_model_status", AsyncMock(return_value=(True, {"qwen3:4b": True})))
    monkeypatch.setattr(main, "_filesystem_ready", lambda: {
        "disk_space_mb": 1024, "disk_ok": True, "audit_log_writable": True,
    })
    monkeypatch.setattr(main, "_warm_result", readiness.WarmResult("slow", 2489.1))
    result = asyncio.run(main.health_ready())
    assert result["status"] == "degraded"
    assert result["checks"]["ollama"] is True
    assert result["checks"]["warm_latency_ms"] == 2489.1 and result["checks"]["warm_target_ms"] == 2000


def test_readiness_tag_list_excludes_cloud_and_remote_aliases(monkeypatch):
    from app import ollama_readiness

    async def response(*args, **kwargs):
        return {"models": [
            {"name":"qwen3:4b"},
            {"name":"example:cloud"},
            {"name":"example:70b-cloud"},
            {"name":"private-alias:latest","remote_host":"https://example.invalid"},
        ]}
    monkeypatch.setattr(ollama_readiness, "_json", response)
    import asyncio
    assert asyncio.run(ollama_readiness._tags(None)) == {"qwen3:4b"}


def test_optional_reasoning_warm_is_distinct_and_logged(monkeypatch, capsys):
    monkeypatch.setattr(main, "settings", replace(
        main.settings, ollama_warm_reasoning=True,
        ollama_fast_model="qwen3:4b", ollama_reasoning_model="qwen3:8b",
    ))
    monkeypatch.setattr(main, "warm_fast_model", AsyncMock(return_value=readiness.WarmResult("ready", 123.0)))
    second = AsyncMock(return_value=readiness.WarmResult("ready", 456.0))
    monkeypatch.setattr(main, "warm_model", second)
    asyncio.run(main._background_warm())
    second.assert_awaited_once_with("qwen3:8b")
    assert capsys.readouterr().out.splitlines() == [
        "Model warm: qwen3:4b in 123.0ms (ready)",
        "Model warm: qwen3:8b in 456.0ms (ready)",
    ]


def test_generation_defaults_and_context_buckets(monkeypatch):
    monkeypatch.setattr(llm, "settings", replace(
        llm.settings, num_ctx=3584, ollama_keep_alive="-1",
        ollama_num_batch=1024, ollama_num_keep=512, ollama_temperature=0,
    ))
    options = llm.ollama.generation_options(512)
    assert options["num_ctx"] == 4096 and options["num_predict"] == 512
    assert options["num_batch"] == 1024 and options["num_keep"] == 512
    assert options["temperature"] == 0 and llm.ollama.keep_alive() == -1


@pytest.mark.parametrize(("running", "expected_state", "loaded"), [
    ([{"model": "qwen3:4b"}], "ready", True),
    ([{"name": "qwen3:8b"}], "degraded", False),
    ([], "degraded", False),
    ([{"name": "qwen3:4b", "remote_host": "https://example.invalid"}], "degraded", False),
    (None, "degraded", None),
])
def test_ready_does_not_confuse_startup_warmth_with_loaded_model(monkeypatch, running, expected_state, loaded):
    responses = [
        httpx.Response(200, json={"models": [{"name": "qwen3:4b"}, {"name": "qwen3:8b"}]}),
        httpx.Response(200, json={"models": running}),
    ]
    requests = local_fixture(monkeypatch, responses)
    monkeypatch.setattr(main, "settings", readiness.settings)
    monkeypatch.setattr(main, "_filesystem_ready", lambda: {
        "disk_space_mb": 1024, "disk_ok": True, "audit_log_writable": True,
    })
    monkeypatch.setattr(main, "_warm_result", readiness.WarmResult("ready", 90))
    result = asyncio.run(main.health_ready())
    assert result["status"] == expected_state
    assert result["checks"]["fast_model_loaded"] is loaded
    assert result["checks"]["model_warm_ms"] == 90
    assert [req.url.path for req in requests] == ["/api/tags", "/api/ps"]
