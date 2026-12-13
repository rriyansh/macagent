import json
from pathlib import Path

from app import phone, safety
from tests.test_phone import AUTH, client_for


def test_phone_activity_keeps_only_auditable_metadata(monkeypatch, tmp_path):
    api, _ = client_for(monkeypatch, tmp_path)
    assert api.get("/api/phone/activity").status_code == 401
    assert api.post("/api/phone/open", json={"bundle":"clipboard-secret-example"}, headers=AUTH).status_code == 403
    log = tmp_path / ".macagent" / "history.jsonl"
    entry = json.loads(log.read_text())
    assert entry["tool"] == "app_open" and entry["args"] == {} and entry["result"] == "denied"
    assert "clipboard-secret" not in log.read_text()
    assert log.stat().st_mode & 0o077 == 0
    assert api.get("/api/phone/activity", headers=AUTH).json()["events"][0]["result"] == "denied"


def test_existing_audit_redacts_clipboard(monkeypatch, tmp_path):
    monkeypatch.setattr(safety, "AUDIT_LOG_DIR", tmp_path)
    monkeypatch.setattr(safety, "AUDIT_LOG_PATH", tmp_path / "audit.log")
    safety.audit_log("clipboard_read", {"text":"clipboard-input"}, "low", None, "clipboard-output", 3)
    row = json.loads((tmp_path / "audit.log").read_text())
    assert row["input"] == {} and row["result"] == "[clipboard content omitted]"


def test_phone_activity_does_not_follow_symlink(monkeypatch, tmp_path):
    api, _ = client_for(monkeypatch, tmp_path)
    outsider = tmp_path / "outside.log"
    outsider.write_text("private")
    state = tmp_path / ".macagent"
    state.mkdir()
    (state / "history.jsonl").symlink_to(outsider)
    assert api.get("/api/phone/activity", headers=AUTH).status_code == 503
    assert outsider.read_text() == "private"
