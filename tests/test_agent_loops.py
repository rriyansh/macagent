
from __future__ import annotations

import asyncio
import uuid

from app import agent as agent_mod
from app.config import settings


def _scripted(responses):
    it = iter(responses)

    async def fake(messages, tools=None, model=None):
        r = next(it)
        yield {"message": {"content": r.get("content", ""), "tool_calls": r.get("tool_calls", [])}}

    return fake


def _run(prompt: str):
    async def go():
        events = []
        async for e in agent_mod.Agent().run(agent_mod.Session(), prompt):
            events.append(e)
        return events

    return asyncio.run(go())


def test_text_fallback_tool_call_then_answer(monkeypatch):
    name = f"_t_{uuid.uuid4().hex[:6]}.txt"
    monkeypatch.setattr(agent_mod.ollama, "chat_stream", _scripted([
        {"content": '{"name": "write_file", "arguments": {"file": "%s", "content": "hi"}}' % name},
        {"content": "Done."},
    ]))
    events = _run("make a file")
    try:
        assert events[-1]["type"] == "final" and events[-1]["files"] == [name]
        assert (settings.workspace / name).read_text() == "hi"
        assert [e["type"] for e in events if e["type"] in {"tool", "result"}] == ["tool", "result"]
    finally:
        (settings.workspace / name).unlink(missing_ok=True)


def test_native_tool_call(monkeypatch):
    monkeypatch.setattr(agent_mod.ollama, "chat_stream", _scripted([
        {"tool_calls": [{"function": {"name": "list_dir", "arguments": {"path": "."}}}]},
        {"content": "Listed."},
    ]))
    events = _run("list")
    assert events[-1]["text"] == "Listed."


def test_self_correction_on_bad_args(monkeypatch):
    monkeypatch.setattr(agent_mod.ollama, "chat_stream", _scripted([
        {"content": '{"name": "read_file", "arguments": {}}'},
        {"content": '{"name": "list_dir", "arguments": {}}'},
        {"content": "ok"},
    ]))
    events = _run("read")
    results = [e for e in events if e["type"] == "result"]
    assert results[0]["ok"] is False and results[1]["ok"] is True


def test_delete_requires_confirmation(monkeypatch):
    name = f"_d_{uuid.uuid4().hex[:6]}.txt"
    target = settings.workspace / name
    target.write_text("x")
    monkeypatch.setattr(agent_mod.ollama, "chat_stream", _scripted([
        {"content": '{"name": "delete_path", "arguments": {"path": "%s"}}' % name},
        {"content": "Please approve the deletion."},
    ]))
    try:
        events = _run("delete it")
        assert any(e["type"] == "confirm" for e in events) and target.exists()
    finally:
        target.unlink(missing_ok=True)
