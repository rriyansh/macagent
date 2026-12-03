from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

from app.tools.macapps import clipboard_read, clipboard_write, clipboard_history_list, clipboard_history_clear


def _run_async(coro):
    return asyncio.run(coro)


class FakeProc:
    def __init__(self, returncode: int, stdout: bytes, stderr: bytes):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr

    async def communicate(self, data=None):
        return self.stdout, self.stderr


def test_clipboard_read(monkeypatch, tmp_path):
    monkeypatch.setattr("app.tools.macapps.CLIPBOARD_HISTORY_PATH", tmp_path / "clipboard_history.json")

    async def fake_run(cmd, timeout=30):
        return 0, "hello world", ""

    monkeypatch.setattr("app.tools.macapps._run", fake_run)
    result = _run_async(clipboard_read({}))
    assert result == "hello world"


def test_clipboard_history_list_empty(monkeypatch, tmp_path):
    monkeypatch.setattr("app.tools.macapps.CLIPBOARD_HISTORY_PATH", tmp_path / "clipboard_history.json")
    result = _run_async(clipboard_history_list({}))
    assert "empty" in result.lower()


def test_clipboard_history_clear(monkeypatch, tmp_path):
    monkeypatch.setattr("app.tools.macapps.CLIPBOARD_HISTORY_PATH", tmp_path / "clipboard_history.json")
    result = _run_async(clipboard_history_clear({}))
    assert "cleared" in result.lower()


def test_clipboard_write(monkeypatch, tmp_path):
    monkeypatch.setattr("app.tools.macapps.CLIPBOARD_HISTORY_PATH", tmp_path / "clipboard_history.json")

    class FakeProc:
        returncode = 0

        async def communicate(self, data=None):
            return b"", b""

    async def fake_create_subprocess_exec(*args, stdin=None, **kwargs):
        return FakeProc()

    monkeypatch.setattr("asyncio.create_subprocess_exec", fake_create_subprocess_exec)
    result = _run_async(clipboard_write({"text": "test copy"}))
    assert "Copied" in result
