"""Phase 3 desktop route never falls back to native app or full-display capture."""
import asyncio
from dataclasses import replace
from types import SimpleNamespace

import httpx

from app import audit, main
from app.native import desktop_preview

PATH = "/api/desktop/preview?app_id=ai.openskydive.fixture"


def test_desktop_route_is_authenticated_and_fail_closed(monkeypatch):
    monkeypatch.setattr(main, "settings", replace(main.settings, token="test-token"))

    async def test():
        # Exercise the real auth dependency; the token is a test fixture only.
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app, client=("127.0.0.1", 1234)),
            base_url="http://127.0.0.1:8765",
        ) as client:
            user = {"Authorization": "Bearer test-token"}
            monkeypatch.delenv("SKYDIVE_PREVIEW", raising=False)
            assert (await client.get(PATH)).status_code == 401
            assert (await client.get(PATH, headers=user)).status_code == 404
            monkeypatch.setenv("SKYDIVE_PREVIEW", "on")
            result = await client.get(PATH, headers=user)
            assert (result.status_code, result.json()["detail"]) == (503, "frame_capture_blocked")
            result = await client.get(PATH, headers=user | {"X-Forwarded-For": "127.0.0.1"})
            assert (result.status_code, result.json()["detail"]) == (403, "skydive_preview_local_only")
            result = await client.get(PATH, headers=user | {"Origin": "https://example.org"})
            assert (result.status_code, result.json()["detail"]) == (403, "skydive_preview_local_only")
            result = await client.get("/api/desktop/preview?app_id=com.apple.Passwords", headers=user)
            assert (result.status_code, result.json()["detail"]) == (403, "frame_capture_blocked")
            monkeypatch.setattr(desktop_preview, "exact_window_session", lambda: SimpleNamespace(
                doctor="MISS Screen Recording\nok   Accessibility"))
            result = await client.get(PATH, headers=user)
            assert (result.status_code, result.json()["detail"]) == (403, "skydive_requires_screen_recording")

    asyncio.run(test())


def test_preview_audit_only_persists_fixed_numeric_metadata(monkeypatch):
    rows = []
    monkeypatch.setattr(audit, "_append", rows.append)
    audit.record_preview("stop", {
        "target_bundle": "ai.openskydive.fixture", "fps": 1, "frames": 2, "bytes": 42,
        "duration_ms": 15, "jpeg": "never persist", "password": "never persist",
    })
    assert rows[0]["preview"] == {"fps": 1, "frames": 2, "bytes": 42}
    assert rows[0]["duration_ms"] == 15
    assert rows[0]["app"] == "ai.openskydive.fixture"
    assert "never persist" not in repr(rows)


def test_authenticated_fixture_stream_reuses_lease_and_audit(monkeypatch):
    from app.native.backend import Window
    from app.native.preview import Frame
    from app.native.share import Lease

    class Source:
        inspections = 0

        async def safe_window(self, window):
            self.inspections += 1
            return self.inspections <= 2

        async def capture(self, window):
            return Frame(window, b"\xff\xd8fixture\xff\xd9", 320, 240)

    window = Window("ai.openskydive.fixture", 4, 5)
    lease = Lease(window, "fixture")
    audits = []
    monkeypatch.setenv("SKYDIVE_PREVIEW", "on")
    monkeypatch.setattr(main, "settings", replace(main.settings, token="test-token"))
    monkeypatch.setattr(desktop_preview, "exact_window_session", lambda: desktop_preview.Session(
        Source(), "ok   Screen Recording\nok   Accessibility"))
    monkeypatch.setattr(desktop_preview.share, "read_lease", lambda _: lease)
    monkeypatch.setattr(audit, "check_writable", lambda: None)
    monkeypatch.setattr(audit, "record_preview", lambda action, stats: audits.append((action, stats)))

    async def test():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app, client=("127.0.0.1", 1234)),
            base_url="http://127.0.0.1:8765",
        ) as client:
            response = await client.get(PATH, headers={"Authorization": "Bearer test-token"})
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-store"
            assert "event: frame" in response.text
            assert "frame_capture_blocked" in response.text
            assert [op for op, _ in audits] == ["start", "stop"]
            assert audits[-1][1]["frames"] == 1
            assert not desktop_preview._SLOT.locked()

    asyncio.run(test())
