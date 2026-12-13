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
