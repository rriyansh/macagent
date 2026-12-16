"""Route-level tests for the unified voice endpoint (S3)."""
import asyncio
import dataclasses
import json

from app import main


class _Request:
    def __init__(self, disconnected=False):
        self._disconnected = disconnected

    async def is_disconnected(self):
        return self._disconnected


def _events(response):
    async def collect():
        return [json.loads(line.removeprefix("data: "))
                async for line in response.body_iterator]
    return asyncio.run(collect())


def test_voice_route_disabled_by_default(monkeypatch):
    monkeypatch.setattr(main, "settings",
                        dataclasses.replace(main.settings, skydive_voice=False))
    response = asyncio.run(main.voice_input(
        main.VoiceIn(session_id="s1", transcript="hello"), _Request()))
    assert response.status_code == 403
    assert json.loads(response.body)["error"] == "skydive_voice_disabled"


def test_voice_route_streams_and_honours_disconnect(monkeypatch):
    # Regression: the handler referenced an undefined `request`, so the
    # NameError was swallowed and disconnects were never honoured.
    monkeypatch.setattr(main, "settings",
                        dataclasses.replace(main.settings, skydive_voice=True))
    monkeypatch.setattr(main, "_desktop_runs", {})

    async def fake_run(session, transcript):
        yield {"type": "status", "text": transcript}
        yield {"type": "final", "run_id": "r1", "text": "done"}

    monkeypatch.setattr(main.agent, "run", fake_run)
    body = main.VoiceIn(session_id="s1", transcript="hello")
    events = _events(asyncio.run(main.voice_input(body, _Request())))
    assert [e["type"] for e in events] == ["status", "final", "run_completed", "done"]

    events = _events(asyncio.run(main.voice_input(body, _Request(disconnected=True))))
    assert [e["type"] for e in events] == ["done"]
