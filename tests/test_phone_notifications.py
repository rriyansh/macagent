import asyncio
import json
from types import SimpleNamespace

import pytest

from app import phone
from app import phone_notifications as notices
from tests.test_phone import AUTH, client_for


def _frames(response):
    return [(frame.splitlines()[0][7:], json.loads(frame.splitlines()[1][6:]))
            for frame in response.text.split("\n\n") if frame.startswith("event: ")]


@pytest.fixture(autouse=True)
def fresh_notices(monkeypatch):
    notices._events.clear()
    monkeypatch.setattr(notices, "STREAM_SECONDS", .025)
    monkeypatch.setattr(notices, "POLL_SECONDS", .003)
    yield
    notices._events.clear()


def test_default_off_and_only_same_origin_authenticated(monkeypatch, tmp_path):
    api, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.delenv("NOTIFY_APPS", raising=False)
    assert api.get("/api/phone/notifications/stream").status_code == 401
    out = api.get("/api/phone/notifications/stream", headers={**AUTH, "Origin": "https://outside.test"})
    assert out.status_code == 403
    out = api.get("/api/phone/notifications/stream", headers={**AUTH, "Sec-Fetch-Site": "cross-site"})
    assert out.status_code == 403
    out = api.get("/api/phone/notifications/stream", headers={**AUTH, "Origin": "http://testserver"})
    assert out.status_code == 200
    assert out.headers["cache-control"] == "no-store"
    assert out.headers["content-type"].startswith("text/event-stream")
    assert _frames(out) == [("state", {"enabled": False})]


def test_only_successful_allowed_phone_events_and_no_bodies(monkeypatch, tmp_path):
    api, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setenv("NOTIFY_APPS", "com.apple.Notes,com.apple.Terminal")
    monkeypatch.setattr(phone, "sys", SimpleNamespace(platform="darwin"))

    async def opened(*_args, **_kwargs):
        async def wait():
            return 0
        return SimpleNamespace(wait=wait)

    monkeypatch.setattr(phone.asyncio, "create_subprocess_exec", opened)
    monkeypatch.setattr(phone.audit, "record", lambda *_args: None)
    monkeypatch.setattr(phone.phone_activity, "log_launch", lambda *_args: None)
    assert api.post("/api/phone/open", headers=AUTH, json={"bundle": "com.apple.Terminal"}).status_code == 403
    assert api.post("/api/phone/open", headers=AUTH, json={"bundle": "com.apple.Notes"}).status_code == 200
    out = api.get("/api/phone/notifications/stream", headers=AUTH)
    frames = _frames(out)
    assert frames[0] == ("state", {"enabled": True})
    assert len(frames) == 2 and frames[1][0] == "notification"
    event = frames[1][1]
    assert set(event) == {"app", "timestamp", "label"}
    assert event["app"] == "com.apple.Notes" and event["label"] == "Opened by MacAgent"
    assert AUTH["Authorization"] not in out.text and "com.apple.Terminal" not in out.text
    monkeypatch.setenv("PHONE_TOKEN", "b" * 64)
    assert api.get("/api/phone/notifications/stream", headers=AUTH).status_code == 401
    second = api.get("/api/phone/notifications/stream", headers={"Authorization": "Bearer " + "b" * 64})
    assert _frames(second) == [("state", {"enabled": True})]


def test_backlog_is_bounded_and_disabling_also_filters_existing_items(monkeypatch):
    approved = {"com.apple.Notes", "com.apple.Terminal"}
    monkeypatch.setenv("NOTIFY_APPS", "com.apple.Notes")
    digest = notices.epoch(AUTH["Authorization"])
    for _ in range(notices.MAX_EVENTS + 5):
        notices.record("com.apple.Notes", "action", digest, approved)
        notices.record("com.apple.Terminal", "action", digest, approved)
    recent = notices.recent(digest, approved)
    assert len(recent) == notices.MAX_EVENTS
    assert all(row["app"] == "com.apple.Notes" and row["label"] == "MacAgent action completed" for row in recent)
    monkeypatch.setenv("NOTIFY_APPS", "")
    assert notices.recent(digest, approved) == []
    monkeypatch.setenv("NOTIFY_APPS", "com.apple.Notes")
    monkeypatch.setattr(notices, "EVENT_TTL", 0)
    assert notices.recent(digest, approved) == []


def test_stream_stops_on_revocation_before_sending_buffered_event(monkeypatch):
    approved = {"com.apple.Notes"}
    monkeypatch.setenv("NOTIFY_APPS", "com.apple.Notes")
    digest = notices.epoch(AUTH["Authorization"])
    notices.record("com.apple.Notes", "opened", digest, approved)

    async def run():
        state = True
        stream = notices.stream(digest, lambda: approved, lambda: state)
        assert (await anext(stream)).startswith("event: state")
        state = False
        with pytest.raises(StopAsyncIteration):
            await anext(stream)

    asyncio.run(run())


def test_concurrent_stream_slots_are_bounded(monkeypatch, tmp_path):
    api, _ = client_for(monkeypatch, tmp_path)
    for _ in range(notices.STREAM_LIMIT):
        assert notices._slots.acquire(blocking=False)
    try:
        assert api.get("/api/phone/notifications/stream", headers=AUTH).status_code == 429
    finally:
        for _ in range(notices.STREAM_LIMIT):
            notices._slots.release()
    monkeypatch.delenv("NOTIFY_APPS", raising=False)
    assert api.get("/api/phone/notifications/stream", headers=AUTH).status_code == 200
