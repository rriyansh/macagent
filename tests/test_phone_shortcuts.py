import asyncio
import hashlib
import stat
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import phone, phone_shortcuts
from tests.test_phone import AUTH, client_for

GET = "/api/phone/shortcuts"
RUN = "/api/phone/shortcuts/run"
INTENT = {**AUTH, "X-MacAgent-Intent": "run-shortcut"}
NAME = "Study – lamp"
ID = hashlib.sha256(NAME.encode("utf-8")).hexdigest()[:32]


def test_phone_catalog_is_paired_default_deny_and_owner_only(monkeypatch, tmp_path):
    api, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.delenv("SHORTCUTS_ALLOW", raising=False)
    monkeypatch.setattr(phone_shortcuts, "available", lambda: True)
    assert api.get(GET).status_code == 401
    assert api.get(GET, headers=AUTH).json() == {"shortcuts": [], "available": False}
    assert api.post(RUN, headers=INTENT, json={"id": ID}).status_code == 403
    monkeypatch.setenv("SHORTCUTS_ALLOW", f"{NAME},Work,{NAME}")
    result = api.get(GET, headers=AUTH)
    assert result.headers["cache-control"] == "no-store"
    assert result.json()["available"] is True
    assert [entry["name"] for entry in result.json()["shortcuts"]] == [NAME, "Work"]
    assert result.json()["shortcuts"][0]["id"] == ID
    assert api.get("/api/shortcuts", headers=AUTH).status_code == 404


@pytest.mark.parametrize("configuration", ["-foo", "Study,,Work", "Study\n,Work", "x" * 121])
def test_invalid_allowlist_fails_closed(monkeypatch, configuration):
    monkeypatch.setenv("SHORTCUTS_ALLOW", configuration)
    assert phone_shortcuts.allowed() == {}


def test_phone_action_requires_intent_exact_id_and_no_extra_inputs(monkeypatch, tmp_path):
    api, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setenv("SHORTCUTS_ALLOW", NAME)
    monkeypatch.setattr(phone_shortcuts, "available", lambda: True)
    runner = AsyncMock(return_value=True)
    monkeypatch.setattr(phone_shortcuts, "run", runner)
    assert api.post(RUN, json={"id": ID}).status_code == 401
    assert api.post(RUN, headers=AUTH, json={"id": ID}).status_code == 403
    assert api.post(RUN, headers=INTENT, json={"id": "f" * 32}).status_code == 403
    assert api.post(RUN, headers=INTENT, json={"id": ID, "input": "extra"}).status_code == 422
    assert api.post(RUN, headers=INTENT, json={"name": NAME}).status_code == 422
    runner.assert_not_awaited()
    assert api.post(RUN, headers=INTENT, json={"id": ID}).json() == {"ok": True}
    runner.assert_awaited_once_with(NAME)
    page = api.get("/api/phone/audit", headers=AUTH)
    assert "shortcut_run" in page.text
    assert NAME not in page.text and ID not in page.text


def test_run_unavailable_audit_failure_or_native_failure_is_sanitized(monkeypatch, tmp_path):
    api, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setenv("SHORTCUTS_ALLOW", NAME)
    runner = AsyncMock(return_value=False)
    monkeypatch.setattr(phone_shortcuts, "run", runner)
    monkeypatch.setattr(phone_shortcuts, "available", lambda: False)
    assert api.post(RUN, headers=INTENT, json={"id": ID}).status_code == 503
    runner.assert_not_awaited()
    monkeypatch.setattr(phone_shortcuts, "available", lambda: True)
    monkeypatch.setattr(phone.audit, "check_writable", lambda: (_ for _ in ()).throw(OSError("secret path")))
    write_failed = api.post(RUN, headers=INTENT, json={"id": ID})
    assert write_failed.status_code == 503 and "secret path" not in write_failed.text
    runner.assert_not_awaited()
    monkeypatch.setattr(phone.audit, "check_writable", lambda: None)
    assert api.post(RUN, headers=INTENT, json={"id": ID}).status_code == 502
    runner.side_effect = TimeoutError("secret native output")
    timed_out = api.post(RUN, headers=INTENT, json={"id": ID})
    assert timed_out.status_code == 504 and "secret native output" not in timed_out.text


def test_native_executable_must_be_system_owned_regular_and_not_writable(monkeypatch):
    monkeypatch.setattr(phone_shortcuts.sys, "platform", "darwin")
    file = SimpleNamespace(st_mode=stat.S_IFREG | 0o755, st_uid=0)
    monkeypatch.setattr(phone_shortcuts, "EXECUTABLE", SimpleNamespace(lstat=lambda: file))
    monkeypatch.setattr(phone_shortcuts.os, "access", lambda *_: True)
    assert phone_shortcuts.available()
    for mode, uid in ((stat.S_IFREG | 0o775, 0), (stat.S_IFLNK | 0o755, 0), (stat.S_IFREG | 0o755, 501)):
        file.st_mode, file.st_uid = mode, uid
        assert not phone_shortcuts.available()


def test_fixed_native_argv_discards_stdio_and_kills_on_timeout(monkeypatch):
    monkeypatch.setenv("SHORTCUTS_ALLOW", NAME)
    monkeypatch.setenv("PHONE_TOKEN", "private")
    monkeypatch.setattr(phone_shortcuts, "available", lambda: True)
    monkeypatch.setattr(phone_shortcuts, "TIMEOUT", 0.01)

    class Process:
        returncode = None
        killed = False

        async def wait(self):
            if self.killed:
                return -9
            await asyncio.Event().wait()

        def kill(self):
            self.killed = True

    proc = Process()
    subprocess = AsyncMock(return_value=proc)
    monkeypatch.setattr(phone_shortcuts.asyncio, "create_subprocess_exec", subprocess)
    with pytest.raises(TimeoutError):
        asyncio.run(phone_shortcuts.run(NAME))
    assert proc.killed
    args, options = subprocess.await_args
    assert args == ("/usr/bin/shortcuts", "run", NAME)
    assert options["stdin"] == options["stdout"] == options["stderr"] == asyncio.subprocess.DEVNULL
    assert "PHONE_TOKEN" not in options["env"]
    with pytest.raises(phone_shortcuts.ShortcutUnavailable):
        asyncio.run(phone_shortcuts.run("not allowed"))
    assert subprocess.await_count == 1
