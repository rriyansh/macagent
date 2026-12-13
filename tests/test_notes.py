import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import agent
from app.safety import ToolError
from app.tools import TOOLS, macapps


def test_apple_note_uses_fixed_stdin_script_and_escaped_arguments(monkeypatch):
    monkeypatch.setattr(macapps, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(macapps, "settings", replace(macapps.settings, app_control=True))
    process = SimpleNamespace(returncode=0, communicate=AsyncMock())
    spawn = AsyncMock(return_value=process)
    monkeypatch.setattr(macapps.asyncio, "create_subprocess_exec", spawn)
    title = '-o "Sample"'
    content = '<img src="https://example.invalid/track">\nplain & safe'
    note = TOOLS["create_note"]
    assert note.risk_level == "high"
    assert asyncio.run(note.run({"title": title, "content": content})).startswith("Created a note")
    executable, source, title_argv, body = spawn.await_args.args
    assert (executable, source, title_argv) == ("/usr/bin/osascript", "-", "title:" + title)
    assert "&lt;img" in body and "<img" not in body and "plain &amp; safe" in body
    fixed_script = process.communicate.await_args.args[0]
    assert b"make new note" in fixed_script and b"com.apple.Notes" in fixed_script
    assert b"example.invalid" not in fixed_script and b"Sample" not in fixed_script


def test_apple_note_is_gated_and_bounds_input(monkeypatch):
    monkeypatch.setattr(macapps, "sys", SimpleNamespace(platform="darwin"))
    spawn = AsyncMock()
    monkeypatch.setattr(macapps.asyncio, "create_subprocess_exec", spawn)
    args = {"title": "Sample", "content": "valid"}
    monkeypatch.setattr(macapps, "settings", replace(macapps.settings, app_control=False))
    with pytest.raises(ToolError, match="disabled"):
        asyncio.run(TOOLS["create_note"].run(args))
    monkeypatch.setattr(macapps, "settings", replace(macapps.settings, app_control=True))
    with pytest.raises(ToolError, match="8 KiB"):
        asyncio.run(TOOLS["create_note"].run(args | {"content": "é" * 5000}))
    with pytest.raises(ToolError, match="1–120"):
        asyncio.run(TOOLS["create_note"].run(args | {"title": "a\nb"}))
    spawn.assert_not_awaited()


def test_agent_queues_apple_note_without_running_it(monkeypatch):
    spawn = AsyncMock()
    monkeypatch.setattr(macapps.asyncio, "create_subprocess_exec", spawn)
    tool = TOOLS["create_note"]
    call = agent.ToolCall("create_note", {"title": "Sample", "content": "Body"}, "note-id")
    results = asyncio.run(agent._execute_parallel([call], {tool.name: tool}, set()))
    assert results[0][:2] == ("note-id", "create_note")
    assert results[0][2].startswith("CONFIRMATION_REQUIRED:")
    spawn.assert_not_awaited()
