"""Run the BYOK-session dry fixture without access to the screen, network or OS input."""
from __future__ import annotations

import asyncio
import json

from .core import Consent, FIXTURE_BUNDLE, Observation, Proposal, Session, Window


class FakeWindow:
    def __init__(self, window: Window):
        self.window = window
        self.revision = 1
        self.actions: list[str] = []

    async def observe(self, window: Window) -> Observation:
        assert window == self.window
        # Placeholder bytes only; the offline fixture never opens or emits them.
        return Observation(window, self.revision, True, b"\xff\xd8fixture\xff\xd9")

    async def still_current(self, observation: Observation) -> bool:
        return observation.window == self.window and observation.revision == self.revision

    async def apply_fixture(self, observation: Observation, proposal: Proposal) -> None:
        assert await self.still_current(observation)
        self.actions.append(proposal.kind)
        self.revision += 1


class FakePlanner:
    name = "fake"
    remote = False

    async def propose(self, instruction: str, observation: Observation) -> Proposal:
        return {1: Proposal("focus_search"), 2: Proposal("type_search", "Demo"),
                3: Proposal("done")}[observation.revision]


async def run() -> dict:
    target = Window(FIXTURE_BUNDLE, 1, 1, "fixture-instance")
    window = FakeWindow(target)
    session = Session(Consent(target, "fake", allow_fixture_input=True, exact_text="Demo"),
                      window, FakePlanner())
    actions = await session.run("Focus the fixture search field and type Demo.")
    return {"actions": actions, "backend": "mock", "native_input_events": 0, "network_requests": 0}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run())))
