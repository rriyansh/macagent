from types import SimpleNamespace

from app import phone, phone_quick
from tests.test_phone import AUTH, client_for


def test_only_fixed_actions_and_sleep_requires_explicit_consent(monkeypatch, tmp_path):
    api, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setattr(phone, "sys", SimpleNamespace(platform="darwin"))
    calls = []
    async def action(action_id):
        calls.append(action_id)
        return True, "Volume: 35%"
    monkeypatch.setattr(phone_quick, "run", action)
    path = "/api/phone/quick-actions"
    assert api.get(path).status_code == 401
    assert api.post(path, json={"action":"shell"}, headers=AUTH).status_code == 404
    assert api.post(path, json={"action":"volume-up","args":{"script":"unexpected"}}, headers=AUTH).status_code == 422
    assert api.post(path, json={"action":"sleep"}, headers=AUTH).status_code == 409
    assert api.post(path, json={"action":"volume-up"}, headers=AUTH).json() == {"ok":True,"message":"Volume: 35%"}
    assert calls == ["volume-up"]
    assert "Volume: 35%" not in (tmp_path / ".macagent" / "audit.jsonl").read_text()
