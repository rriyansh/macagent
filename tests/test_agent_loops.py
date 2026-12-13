
from __future__ import annotations

import asyncio
import uuid

from app import agent as agent_mod
from app.config import settings


def _scripted(responses):
    it = iter(responses)

    async def fake(messages, user_text, schemas=None):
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
    monkeypatch.setattr(agent_mod.ollama, "route_and_stream", _scripted([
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
    monkeypatch.setattr(agent_mod.ollama, "route_and_stream", _scripted([
        {"tool_calls": [{"function": {"name": "list_dir", "arguments": {"path": "."}}}]},
        {"content": "Listed."},
    ]))
    events = _run("list")
    assert events[-1]["text"] == "Listed."


def test_self_correction_on_bad_args(monkeypatch):
    monkeypatch.setattr(agent_mod.ollama, "route_and_stream", _scripted([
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
    monkeypatch.setattr(agent_mod.ollama, "route_and_stream", _scripted([
        {"content": '{"name": "delete_path", "arguments": {"path": "%s"}}' % name},
        {"content": "Please approve the deletion."},
    ]))
    try:
        events = _run("delete it")
        assert any(e["type"] == "confirm" for e in events) and target.exists()
    finally:
        target.unlink(missing_ok=True)


def _native(name, args=None, call_id=None):
    row = {"function": {"name": name, "arguments": args if args is not None else {}}}
    return row | {"id": call_id} if call_id else row


def test_parallel_three_calls_share_exact_followup_ids(monkeypatch):
    from copy import deepcopy

    monkeypatch.setattr(agent_mod, "system_prompt", lambda: "Fixture assistant.")
    entered = []
    wire_messages = []

    async def exercise():
        all_running = asyncio.Event()

        async def record(tool, args):
            entered.append(tool.name)
            if len(entered) == 3:
                all_running.set()
            await asyncio.wait_for(all_running.wait(), 1)
            return f"fixture {tool.name}"

        async def fixture(messages, user_text, schemas):
            wire_messages.append(deepcopy(messages))
            if len(wire_messages) == 1:
                yield {"message": {"tool_calls": [
                    _native("list_dir", {"path": "."}, "one"),
                    _native("battery_status"),
                ]}}
                yield {"message": {"tool_calls": [
                    _native("battery_status", "bad-json"),
                    _native("system_info", {}, "three"),
                ]}}
            else:
                yield {"message": {"content": "Three results received."}}

        monkeypatch.setattr(agent_mod, "_execute", record)
        monkeypatch.setattr(agent_mod.ollama, "route_and_stream", fixture)
        agent = agent_mod.Agent()
        session = agent_mod.Session()
        events = [item async for item in agent.run(session, "Check three things")]
        assert events[-1]["text"] == "Three results received."
        next_turn = [item async for item in agent.run(session, "Summarize again")]
        assert next_turn[-1]["type"] == "final"

    asyncio.run(exercise())
    assert len(entered) == 3
    followup = wire_messages[1]
    assert followup[-4]["content"] == ""
    calls, results = followup[-4]["tool_calls"], followup[-3:]
    assert [call["function"]["index"] for call in calls] == [0, 1, 2]
    assert len({call["id"] for call in calls}) == 3
    assert calls[0]["id"] == "one" and calls[2]["id"] == "three"
    assert all(task["tool_call_id"] == call["id"] and task["tool_name"] == call["function"]["name"]
               for call, task in zip(calls, results, strict=True))
    assert all(task["role"] == "tool" for task in results)
    assert wire_messages[2][1:3] == [
        {"role": "user", "content": "Check three things"},
        {"role": "assistant", "content": "Three results received."},
    ]


def test_call_budget_and_replayed_provider_ids(monkeypatch):
    queued = []
    wire = []

    async def dispatch(tool, args):
        queued.append(args["path"])
        return "fixture"

    async def fixture(messages, question, schemas):
        wire.append(messages[-1].copy())
        turn = len(wire)
        if turn == 1:
            calls = [_native("list_dir", {"path": str(i)}, f"id{i}") for i in range(7)]
        elif turn == 2:
            calls = [_native("list_dir", {"path": str(i)}, f"id{i - 7}") for i in range(7, 14)]
        else:
            calls = [_native("list_dir", {"path": "not-run"}, "more")]
        yield {"message": {"tool_calls": calls}}

    monkeypatch.setattr(agent_mod, "_execute", dispatch)
    monkeypatch.setattr(agent_mod.ollama, "route_and_stream", fixture)
    result = _run("list some folders")
    assert queued == [str(index) for index in range(10)]
    assert len(wire) == 3
    assert "tool-call limit" in result[-1]["text"]
    assert wire[2]["tool_call_id"] not in {f"id{i}" for i in range(7)}


def test_unsupported_tool_schema_uses_text_observations_only_in_that_turn(monkeypatch):
    import json

    requests = []

    async def tool_result(tool, args):
        return "fixture path"

    async def fixture(messages, question, schemas):
        requests.append(bool(schemas))
        if len(requests) == 1:
            raise agent_mod.OllamaError("model does not support tools")
        if len(requests) == 2:
            yield {"message": {"content": '{"name":"list_dir","arguments":{"path":"."}}'}}
        elif len(requests) == 3:
            content = messages[-1]["content"]
            assert messages[-1]["role"] == "user" and content.startswith("TOOL_RESULT ")
            assert json.loads(content.removeprefix("TOOL_RESULT "))["tool_call_id"].startswith("call_")
            yield {"message": {"content": "Listed."}}
        else:
            yield {"message": {"content": "New turn."}}

    async def exercise():
        agent = agent_mod.Agent()
        session = agent_mod.Session()
        assert [e async for e in agent.run(session, "list directory")][-1]["type"] == "final"
        assert [e async for e in agent.run(session, "do something else")][-1]["type"] == "final"

    monkeypatch.setattr(agent_mod.ollama, "route_and_stream", fixture)
    monkeypatch.setattr(agent_mod, "_execute", tool_result)
    asyncio.run(exercise())
    assert requests == [True, False, False, True]


def test_fit_drops_whole_tool_group_and_keeps_current_user():
    def assistant(identifier):
        return {"role": "assistant", "content": "", "tool_calls": [{"id": identifier}]}

    def result(identifier):
        return {"role": "tool", "tool_call_id": identifier, "content": "fixture " * 80}

    current_user = {"role": "user", "content": "this turn"}
    messages = [{"role": "system", "content": "system"}, {"role": "user", "content": "old " * 100},
                {"role": "assistant", "content": "old " * 100}, current_user,
                assistant("discarded"), result("discarded"), assistant("kept"), result("kept")]
    agent_mod.fit(messages, 120, current_user)
    assert messages[1] is current_user
    assert messages[2]["tool_calls"][0]["id"] == messages[3]["tool_call_id"] == "kept"
