import asyncio
import json

import pytest
from fastapi import HTTPException

from app import main
from app.run_control import CURRENT_DESKTOP_RUN, DesktopRun, task_permit
from app.safety import queue_confirmation, resolve_confirmation


class Request:
    async def is_disconnected(self):
        return False


def events(response):
    async def receive():
        async for line in response.body_iterator:
            yield json.loads(line.removeprefix("data: "))
    return receive()


def test_queued_stop_is_scoped_and_never_dispatches(monkeypatch):
    async def run():
        semaphore = asyncio.Semaphore(0)
        monkeypatch.setattr(main, "run_lock", semaphore)
        monkeypatch.setattr(main, "_desktop_runs", {})

        async def not_dispatched(*args):
            raise AssertionError("Stopped queued work was dispatched")
            yield

        monkeypatch.setattr(main.agent, "run", not_dispatched)
        body = main.ChatIn(message="fixture", session_id="test-session-a", task_id="test-task-00001")
        waiting = asyncio.Event()

        async def consume():
            stream = events(await main.chat(body, Request()))
            assert (await anext(stream))["type"] == "task_accepted"
            assert (await anext(stream))["type"] == "status"
            waiting.set()
            return [item["type"] async for item in stream]

        consumer = asyncio.create_task(consume())
        await asyncio.wait_for(waiting.wait(), timeout=1)
        await asyncio.sleep(0)
        with pytest.raises(HTTPException) as wrong:
            await main.stop_chat(main.TaskRef(session_id="test-session-b", task_id=body.task_id))
        assert wrong.value.status_code == 404
        assert await main.stop_chat(main.TaskRef(session_id=body.session_id, task_id=body.task_id)) == {"status": "stop_requested"}
        assert await asyncio.wait_for(consumer, timeout=1) == ["task_stopped", "done"]
        semaphore.release()
        await asyncio.wait_for(semaphore.acquire(), timeout=1)

    asyncio.run(run())


def test_disconnect_releases_permit_even_when_consumer_is_cancelled():
    async def run():
        semaphore = asyncio.Semaphore(1)
        acquired = asyncio.Event()

        async def consumer():
            async with task_permit(semaphore, DesktopRun()) as granted:
                assert granted
                acquired.set()
                await asyncio.Event().wait()

        task = asyncio.create_task(consumer())
        await asyncio.wait_for(acquired.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(semaphore.acquire(), 1)
        semaphore.release()

    asyncio.run(run())


def test_stopping_finished_review_revokes_only_this_runs_approval(monkeypatch):
    async def run():
        monkeypatch.setattr(main, "run_lock", asyncio.Semaphore(1))
        monkeypatch.setattr(main, "_desktop_runs", {})
        executed = []

        async def fake_run(session, prompt):
            async def action():
                executed.append(prompt)
                return "executed"
            _, pid, _ = queue_confirmation(prompt, action, asynchronous=True).split(":", 2)
            yield {"type": "confirm", "id": pid}
            yield {"type": "awaiting_approval", "count": 1}
            yield {"type": "final", "run_id": "fixture", "text": "Review"}

        async def prepare(sid, task):
            stream = events(await main.chat(main.ChatIn(message=sid, session_id=sid, task_id=task), Request()))
            return next(ev["id"] for ev in [item async for item in stream] if ev["type"] == "confirm")

        monkeypatch.setattr(main.agent, "run", fake_run)
        one = await prepare("session-one", "test-task-00011")
        two = await prepare("session-two", "test-task-00022")
        assert await main.stop_chat(main.TaskRef(session_id="session-one", task_id="test-task-00011")) == {"status": "stopped"}
        assert "expired" in await resolve_confirmation(one, True)
        assert "executed" == await resolve_confirmation(two, True)
        assert executed == ["session-two"]

    asyncio.run(run())


def test_stop_does_not_cancel_dispatched_work_but_skips_remaining_batches(monkeypatch):
    from app import agent

    async def run():
        dispatched = asyncio.Event()
        finish = asyncio.Event()
        started = []
        cancelled = []

        async def hold(_tool, args):
            started.append(args)
            dispatched.set()
            try:
                await finish.wait()
            except asyncio.CancelledError:
                cancelled.append(args)
                raise
            return "done"

        monkeypatch.setattr(agent, "PARALLEL_TOOL_CALLS", 1)
        monkeypatch.setattr(agent, "_execute", hold)
        tool = agent.TOOLS["battery_status"]
        control = DesktopRun()
        token = CURRENT_DESKTOP_RUN.set(control)
        try:
            task = asyncio.create_task(agent._execute_parallel([
                agent.ToolCall(name=tool.name, arguments={}, call_id="one"),
                agent.ToolCall(name=tool.name, arguments={}, call_id="two"),
            ], {tool.name: tool}, set()))
            await asyncio.wait_for(dispatched.wait(), timeout=1)
            control.stop.set()
            assert not task.done()
            finish.set()
            result = await asyncio.wait_for(task, timeout=1)
            assert len(started) == 1 and not cancelled
            assert len(result) == 1 and result[0][0] == "one"
        finally:
            CURRENT_DESKTOP_RUN.reset(token)

    asyncio.run(run())
