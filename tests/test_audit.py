import asyncio
import json
from types import SimpleNamespace

from app import audit
from app.agent import _execute
from tests.test_phone import AUTH, client_for


def test_audit_paginates_and_does_not_store_secret(monkeypatch, tmp_path):
    api, _ = client_for(monkeypatch, tmp_path)
    for i in range(53):
        audit.record("clipboard_read", {"token":"known-test-secret","i":i}, "low", True, i, "desktop")
    assert api.get("/api/phone/audit").status_code == 401
    first = api.get("/api/phone/audit?page=1", headers=AUTH).json()
    last = api.get("/api/phone/audit?page=2", headers=AUTH).json()
    assert first["has_more"] and len(first["events"]) == 50
    assert not last["has_more"] and len(last["events"]) == 3
    assert first["events"][0]["duration_ms"] == 52
    log = (tmp_path / ".macagent" / "audit.jsonl").read_text()
    assert "known-test-secret" not in log and '"token"' not in log


def test_desktop_execution_audits_outcome_without_output(monkeypatch, tmp_path):
    client_for(monkeypatch, tmp_path)
    async def perform(args):
        return "private-tool-result"
    tool = SimpleNamespace(name="clipboard_read", risk_level="low", run=perform)
    assert asyncio.run(_execute(tool, {"secret":"private-tool-input"})) == "private-tool-result"
    raw = (tmp_path / ".macagent" / "audit.jsonl").read_text()
    assert "private-tool-input" not in raw and "private-tool-result" not in raw
    assert json.loads(raw)["result_ok"]


def test_five_desktop_and_phone_invocations_are_recorded(monkeypatch, tmp_path):
    from app import phone, phone_actions

    api, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setattr(phone, "sys", SimpleNamespace(platform="darwin"))
    async def is_running(bundle):
        return True
    async def action(bundle, action_id):
        return {"ok": True, "stdout": "", "stderr": "", "duration_ms": 0}
    monkeypatch.setattr(phone, "native_app_running", is_running)
    monkeypatch.setattr(phone_actions, "run", action)
    async def desktop(args):
        return "known-secret-output"
    tool = SimpleNamespace(name="clipboard_read", risk_level="low", run=desktop)

    for _ in range(2):
        assert api.post("/api/phone/action", headers=AUTH, json={
            "bundle":"com.apple.Notes", "action_id":"new-note",
        }).json()["ok"]
    for _ in range(3):
        assert asyncio.run(_execute(tool, {"password":"known-secret-args"}))
    path = tmp_path / ".macagent" / "audit.jsonl"
    contents = path.read_text()
    rows = [json.loads(line) for line in contents.splitlines()]
    assert [row["source"] for row in rows] == ["phone", "phone", "desktop", "desktop", "desktop"]
    assert "known-secret" not in contents
