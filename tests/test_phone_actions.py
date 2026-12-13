import json
from types import SimpleNamespace

from app import phone, phone_actions
from tests.test_phone import AUTH, client_for


def test_actions_are_fixed_authenticated_and_audited(monkeypatch, tmp_path):
    api, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setattr(phone, "sys", SimpleNamespace(platform="darwin"))
    calls = []

    async def running(bundle):
        return True

    async def execute(bundle, action_id):
        calls.append((bundle, action_id))
        return {"ok": True, "stderr": "", "stdout": "", "duration_ms": 1.2}
    monkeypatch.setattr(phone, "native_app_running", running)
    monkeypatch.setattr(phone_actions, "run", execute)
    path = "/api/phone/menu_action"
    request = {"bundle":"com.apple.Notes", "action_id":"new-note"}
    assert api.post(path, json=request).status_code == 401
    assert api.post(path, json={**request, "script":"user-supplied"}, headers=AUTH).status_code == 422
    assert api.post(path, json={**request, "bundle":"com.apple.Terminal"}, headers=AUTH).status_code == 403
    assert api.post(path, json=request, headers=AUTH).json()["ok"]
    assert calls == [("com.apple.Notes", "new-note")]
    log = (tmp_path / ".macagent" / "audit.jsonl").read_text()
    rows = [json.loads(line) for line in log.splitlines()]
    assert [row["result_ok"] for row in rows] == [False, True]
    assert all(len(row["args_hash"]) == 64 and row["source"] == "phone" for row in rows)
    assert not any(needle in log for needle in ("new-note", "com.apple", "user-supplied"))
    assert "keystroke" not in json.dumps(phone_actions.manifest()).lower()
