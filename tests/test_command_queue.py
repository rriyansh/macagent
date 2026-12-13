import asyncio

from app import main


def test_command_can_complete_with_only_one_available_permit(monkeypatch):
    async def run():
        permit = asyncio.Semaphore(1)
        monkeypatch.setattr(main, "run_lock", permit)
        monkeypatch.setattr(main, "request_queue", main.PriorityRequestQueue(permit))

        async def fake_agent(session, prompt):
            yield {"type": "final", "text": "fixture completed"}

        monkeypatch.setattr(main.agent, "run", fake_agent)
        payload = main.CommandIn(command="Check fixture", session_id="regression")
        result = await asyncio.wait_for(main.command(payload), timeout=1)
        assert result["output"] == "fixture completed"

    asyncio.run(run())


def test_cancelled_command_does_not_start_after_waiting_for_a_permit():
    async def run():
        sem = asyncio.Semaphore(1)
        queue = main.PriorityRequestQueue(sem)
        events = []

        async def obsolete():
            events.append("obsolete")

        async def current():
            events.append("current")
            return "ok"

        await sem.acquire()
        task = asyncio.create_task(queue.submit(0, obsolete))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        sem.release()
        assert await asyncio.wait_for(queue.submit(0, current), 1) == "ok"
        assert events == ["current"]

    asyncio.run(run())
