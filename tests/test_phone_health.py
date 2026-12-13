import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from app import phone, phone_health

AUTH = {"Authorization": "Bearer " + "a" * 64}
URL = "/api/phone/health_stream"


def _api(monkeypatch, *, count=2):
    monkeypatch.setenv("PHONE_TOKEN", "a" * 64)
    monkeypatch.setattr(phone_health, "MAX_SAMPLES", count)
    monkeypatch.setattr(phone_health, "INTERVAL_SECONDS", 0)
    monkeypatch.setattr(phone, "HEALTH_SLOTS", asyncio.Semaphore(2))

    def request(headers=None, **kwargs):
        async def make():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=phone.app), base_url="http://testserver",
            ) as client:
                return await client.get(URL, headers=headers, **kwargs)
        return asyncio.run(make())
    return request


def _events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def test_health_requires_auth_header_and_cap(monkeypatch):
    get = _api(monkeypatch)
    sample = AsyncMock()
    monkeypatch.setattr(phone.HEALTH, "get", sample)
    assert get().status_code == 401
    assert get(params={"token": "a" * 64}).status_code == 401
    monkeypatch.setattr(phone, "HEALTH_SLOTS", asyncio.Semaphore(0))
    assert get(AUTH).status_code == 429
    sample.assert_not_awaited()


def test_health_stream_is_finite_private_and_releases_slots(monkeypatch):
    get = _api(monkeypatch)
    payload = {"platform": "unsupported", "cpu_percent": None,
               "ollama": {"state": "idle", "local_models_loaded": 0}}
    sample = AsyncMock(return_value=payload)
    monkeypatch.setattr(phone.HEALTH, "get", sample)
    response = get(AUTH)
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-accel-buffering"] == "no"
    assert _events(response) == [{"type": "health", **payload}] * 2 + [{"type": "ended"}]
    assert sample.await_count == 2
    assert get(AUTH).status_code == 200


def test_health_withholds_sample_after_token_revocation(monkeypatch):
    get = _api(monkeypatch)
    async def revoke(*_):
        monkeypatch.setenv("PHONE_TOKEN", "b" * 64)
        return {"platform": "unsupported"}
    monkeypatch.setattr(phone.HEALTH, "get", revoke)
    assert _events(get(AUTH)) == []
    assert get(AUTH).status_code == 401


def test_native_parser_cpu_and_ram():
    cpu = "CPU usage: 5% user, 5% sys, 90% idle\n"
    assert phone_health.parse_cpu(cpu) is None
    assert phone_health.parse_cpu(cpu + "CPU usage: 10% user, 22.5% sys, 67.5% idle\n") == 32.5
    assert phone_health.parse_cpu(cpu * 2) == 10.0
    vm_stat = (
        "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
        "Pages active:                         4096.\n"
        "Pages wired down:                     2048.\n"
        "Pages occupied by compressor:        2048.\n"
    )
    assert phone_health.parse_memory(vm_stat, "17179869184\n") == {"active_mib": 128, "total_mib": 16384}
    assert phone_health.parse_memory(vm_stat, "unavailable") is None


def test_native_parser_battery_and_network_never_emit_device_details():
    assert phone_health.parse_battery("Now drawing from 'AC Power'\n") is None
    battery = "Now drawing from 'Battery Power'\n -InternalBattery-0 (id=123) 81%; discharging; 4:00 remaining"
    assert phone_health.parse_battery(battery) == {"percent": 81, "source": "battery", "state": "discharging"}
    netstat = (
        "Name Mtu Network Address Ipkts Ierrs Ibytes Opkts Oerrs Obytes Coll\n"
        "en0 1500 <Link#7> 01:02:03:ab:cd:ef 123 0 2097152 88 0 3145728 0\n"
        "en0 1500 192.0.2 192.0.2.111 123 - 99999999 88 - 99999999 -\n"
        "en1 1500 <Link#9> 0a:0b:0c:ab:cd:ef 123 0 1048576 88 0 2097152 0\n"
        "lo0 16384 <Link#1> loopback 123 0 999999999 88 0 999999999 0\n"
    )
    assert phone_health.parse_network(netstat) == {"received_mib": 3, "sent_mib": 5}
    assert phone_health.parse_network("bad") is None


def test_non_mac_snapshot_uses_no_native_calls_and_reports_unselected(monkeypatch):
    monkeypatch.setattr(phone_health.sys, "platform", "linux")
    fail = lambda: pytest.fail("Unexpected native probe")
    monkeypatch.setattr(phone_health, "_PROBES", dict.fromkeys(phone_health._PROBES, fail))
    result = asyncio.run(phone_health._snapshot("http://127.0.0.1:11434", "nvidia"))
    assert result == {
        "platform": "unsupported", "cpu_percent": None, "memory": None, "disk": None,
        "battery": None, "network": None, "ollama": {"state": "not_selected"},
    }


def test_mac_probes_and_ollama_state_are_distinct(monkeypatch):
    monkeypatch.setattr(phone_health.sys, "platform", "darwin")
    monkeypatch.setattr(phone_health, "_PROBES", dict.fromkeys(phone_health._PROBES, lambda: 5))
    client = httpx.AsyncClient

    async def handle(request):
        assert str(request.url) == "http://127.0.0.1:11434/api/ps"
        return httpx.Response(200, json={"models": [
            {"name": "local"}, {"name": "private-cloud"}, {"name": "remote", "remote_host": "test.invalid"},
        ]})

    monkeypatch.setattr(phone_health.httpx, "AsyncClient",
                        lambda **options: client(transport=httpx.MockTransport(handle), **options))
    result = asyncio.run(phone_health._snapshot("http://127.0.0.1:11434", "ollama"))
    assert result == {"platform": "macos", **dict.fromkeys(phone_health._PROBES, 5),
                      "ollama": {"state": "loaded", "local_models_loaded": 1}}


def test_ollama_invalid_and_unreachable_have_distinct_states(monkeypatch):
    client = httpx.AsyncClient
    async def invalid(request):
        return httpx.Response(200, json={"models": "not a list"})
    async def unreachable(request):
        raise httpx.ConnectError("unavailable", request=request)
    for handler, expected in [(invalid, "unknown"), (unreachable, "unreachable")]:
        monkeypatch.setattr(phone_health.httpx, "AsyncClient",
                            lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs))
        assert asyncio.run(phone_health._ollama("http://127.0.0.1:11434", "ollama")) == {"state": expected}


def test_two_viewers_share_one_host_sample(monkeypatch):
    sample = AsyncMock(return_value={"platform": "unsupported"})
    monkeypatch.setattr(phone_health, "_snapshot", sample)
    async def read():
        cache = phone_health.HealthSampler()
        a, b = await asyncio.gather(cache.get("local", "ollama"), cache.get("local", "ollama"))
        assert a == b == {"platform": "unsupported"}
        await cache.get("local", "ollama")
    asyncio.run(read())
    sample.assert_awaited_once_with("local", "ollama")
