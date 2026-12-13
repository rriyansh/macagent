import asyncio
import hashlib
import json
from types import SimpleNamespace

import pytest

from app import audit, phone, phone_clipboard as clipboard
from tests.test_phone import AUTH, client_for


def test_owner_opt_in_required_and_off_by_default(monkeypatch, tmp_path):
    client, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setattr(clipboard, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.delenv("PHONE_CLIPBOARD_ENABLED", raising=False)
    assert client.get("/api/phone/clipboard").status_code == 401
    assert client.get("/api/phone/clipboard", headers=AUTH).status_code == 403
    assert client.post("/api/phone/clipboard", headers=AUTH, json={"text": "hello"}).status_code == 403
    assert "clipboard_enabled" not in client.get("/api/phone/status", headers=AUTH).json()
    monkeypatch.setenv("PHONE_CLIPBOARD_ENABLED", "true")
    assert client.get("/api/phone/status", headers=AUTH).json()["clipboard_enabled"] is True
    monkeypatch.setattr(clipboard, "sys", SimpleNamespace(platform="linux"))
    assert clipboard.enabled() is False


def test_explicit_plain_text_transfers_and_content_free_audit(monkeypatch, tmp_path):
    client, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setattr(clipboard, "enabled", lambda: True)
    private = "private sample 漢字"
    calls = []
    async def transfer(direction, disconnected, value):
        assert not await disconnected()
        calls.append((direction, value))
        return private if direction == "pull" else ""
    monkeypatch.setattr(clipboard, "transfer", transfer)
    path = "/api/phone/clipboard"
    pulled = client.get(path, headers=AUTH)
    assert pulled.json() == {"text": private}
    assert pulled.headers["Cache-Control"] == "no-store"
    assert client.post(path, headers=AUTH, json={"text":private}).json() == {"ok": True}
    assert calls == [("pull", b""), ("push", private.encode())]
    raw = (tmp_path / ".macagent" / "audit.jsonl").read_text()
    assert private not in raw and "args_hash" not in raw
    assert hashlib.sha256(private.encode()).hexdigest() not in raw
    assert [json.loads(row)["tool"] for row in raw.splitlines()] == ["clipboard_pull", "clipboard_push"]
    rows, _ = audit.page(1)
    assert [row["tool"] for row in rows] == ["clipboard_push", "clipboard_pull"]
    assert all("args_hash" not in row for row in rows)


def test_push_rejects_invalid_or_large_requests_before_native_call(monkeypatch, tmp_path):
    client, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setattr(clipboard, "enabled", lambda: True)
    async def do_not_run(*args):
        pytest.fail("Invalid request called native transfer")
    monkeypatch.setattr(clipboard, "transfer", do_not_run)
    path = "/api/phone/clipboard"
    assert client.post(path, headers=AUTH, json={"text":"x","extra":True}).status_code == 422
    assert client.post(path, headers=AUTH, json={"text":123}).status_code == 422
    assert client.post(path, headers=AUTH, json={"text":"四" * 4000}).status_code == 413
    assert client.post(path, headers=AUTH, json={"text":"\x00binary"}).status_code == 415
    headers = {**AUTH, "Content-Type":"application/json"}
    assert client.post(path, headers=headers, content=b'{"text":"\\ud800"}').status_code == 415
    assert client.post(path, headers=headers, content=b"[ " + b" " * phone.MAX_CLIPBOARD_REQUEST).status_code == 413
    assert client.post(path, headers=AUTH, content="hello").status_code == 415
    assert not (tmp_path / ".macagent" / "audit.jsonl").exists()


def test_native_commands_bounded_output_and_fixed_arguments(monkeypatch):
    calls = []
    killed = []
    output = [b"hello"]
    class FakeProcess:
        returncode = None
        def __init__(self):
            self.stdout = asyncio.StreamReader(limit=clipboard.MAX_BYTES + 1)
            self.stdout.feed_data(output[0])
            self.stdout.feed_eof()
        async def communicate(self, input=None):
            if input is not None:
                calls.append(input)
            self.returncode = self.returncode or 0
            return None, None
        async def wait(self):
            self.returncode = self.returncode or 0
            return self.returncode
        def kill(self):
            self.returncode = -9
            killed.append(True)
    async def start(*argv, **kwargs):
        calls.append(argv)
        assert kwargs["limit"] == clipboard.MAX_BYTES + 1
        assert all("TOKEN" not in key for key in kwargs["env"])
        return FakeProcess()
    monkeypatch.setattr(clipboard.asyncio, "create_subprocess_exec", start)
    assert asyncio.run(clipboard._native("pull")) == "hello"
    assert asyncio.run(clipboard._native("push", b"new")) == ""
    assert calls == [("/usr/bin/pbpaste","-Prefer","txt"), ("/usr/bin/pbcopy",), b"new"]
    output[0] = b"x" * (clipboard.MAX_BYTES + 1)
    with pytest.raises(clipboard.TextTooLarge):
        asyncio.run(clipboard._native("pull"))
    assert killed
    output[0] = b"{\\rtf1 styled}"
    with pytest.raises(clipboard.InvalidText):
        asyncio.run(clipboard._native("pull"))
    output[0] = b"\xff\x00"
    with pytest.raises(clipboard.InvalidText):
        asyncio.run(clipboard._native("pull"))


def test_disconnect_and_timeout_cancel_pending_native_transfer(monkeypatch):
    cancelled = []
    async def native(*args):
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.append(True)
    monkeypatch.setattr(clipboard, "_native", native)
    states = iter((False, True))
    async def disconnected():
        return next(states)
    with pytest.raises(clipboard.ClientDisconnected):
        asyncio.run(clipboard.transfer("pull", disconnected))
    monkeypatch.setattr(clipboard, "TIMEOUT_SECONDS", 0.01)
    async def connected():
        return False
    with pytest.raises(TimeoutError):
        asyncio.run(clipboard.transfer("push", connected, b"x"))
    assert len(cancelled) == 2
