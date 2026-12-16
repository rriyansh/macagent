"""Observe, propose and apply within one explicitly approved fixture window."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal, Protocol, TypeVar

FIXTURE_BUNDLE = "ai.openskydive.fixture"
ProviderName = str
T = TypeVar("T")


class SessionStopped(Exception):
    pass


class SessionDenied(Exception):
    """A fixed code safe for reports; never contains user or model data."""


@dataclass(frozen=True)
class Window:
    bundle: str
    pid: int
    window_id: int
    process_instance: str


@dataclass(frozen=True)
class Consent:
    window: Window
    provider: ProviderName
    share_screen: bool = False
    allow_fixture_input: bool = False
    exact_text: str = field(default="", repr=False)


@dataclass(frozen=True)
class Observation:
    window: Window
    revision: int
    verified_public_fixture: bool
    jpeg: bytes = field(repr=False)


@dataclass(frozen=True)
class Proposal:
    kind: Literal["focus_search", "type_search", "done"]
    text: str = field(default="", repr=False)


class WindowPort(Protocol):
    async def observe(self, window: Window) -> Observation:
        """Capture only this exact current window after pre-capture privacy checks."""
    async def still_current(self, observation: Observation) -> bool:
        """Check current process instance, window, revision and privacy state."""
    async def apply_fixture(self, observation: Observation, proposal: Proposal) -> None:
        """Atomically revalidate scope at dispatch; do not synthesize global keys."""


class Planner(Protocol):
    name: ProviderName
    remote: bool
    async def propose(self, instruction: str, observation: Observation) -> Proposal: ...


class Session:
    def __init__(self, consent: Consent, window: WindowPort, planner: Planner):
        self.consent, self.window, self.planner = consent, window, planner
        self._stop = asyncio.Event()
        self._active = False

    def stop(self) -> None:
        """Prevent new dispatch and cancel in-flight work; not an undo."""
        self._stop.set()

    def _guard(self) -> None:
        if self._stop.is_set():
            raise SessionStopped()

    async def _wait(self, turn: Callable[[], Awaitable[T]], timeout: float) -> T:
        self._guard()
        async def invoke() -> T:
            return await turn()
        operation = asyncio.create_task(invoke())
        stop = asyncio.create_task(self._stop.wait())
        try:
            done, _ = await asyncio.wait((operation, stop), timeout=timeout,
                                         return_when=asyncio.FIRST_COMPLETED)
            if stop in done or self._stop.is_set():
                raise SessionStopped()
            if operation not in done:
                raise SessionDenied("session_step_timeout")
            return operation.result()
        finally:
            for task in (operation, stop):
                if not task.done():
                    task.cancel()
            await asyncio.gather(operation, stop, return_exceptions=True)

    async def run(self, instruction: str) -> tuple[str, ...]:
        self._guard()
        if self._active:
            raise SessionDenied("session_busy")
        if not instruction.strip() or len(instruction) > 1000:
            raise SessionDenied("instruction_invalid")
        consent = self.consent
        if (consent.window.bundle != FIXTURE_BUNDLE or consent.window.pid <= 0
                or consent.window.window_id <= 0 or not consent.window.process_instance):
            raise SessionDenied("fixture_window_required")
        if self.planner.name != consent.provider or (self.planner.remote and not consent.share_screen):
            raise SessionDenied("provider_share_not_approved")
        self._active = True
        recorded: list[str] = []
        try:
            for _ in range(3):
                obs = await self._wait(lambda: self.window.observe(consent.window), 2)
                if (obs.window != consent.window or obs.verified_public_fixture is not True
                        or len(obs.jpeg) > 300_000 or not obs.jpeg.startswith(b"\xff\xd8")
                        or not obs.jpeg.endswith(b"\xff\xd9")):
                    raise SessionDenied("frame_capture_blocked")
                if not await self._wait(lambda: self.window.still_current(obs), 1):
                    raise SessionDenied("window_or_frame_changed")
                action = await self._wait(lambda: self.planner.propose(instruction, obs), 20)
                if not isinstance(action, Proposal):
                    raise SessionDenied("proposal_invalid")
                if action.kind == "done" and not action.text:
                    return (*recorded, "done")
                if not consent.allow_fixture_input:
                    raise SessionDenied("fixture_input_not_approved")
                if action.kind == "focus_search" and not action.text and not recorded:
                    pass
                elif (action.kind == "type_search" and recorded == ["focus_search"]
                      and action.text == consent.exact_text and 0 < len(action.text) <= 80
                      and all(c.isprintable() for c in action.text)):
                    pass
                else:
                    raise SessionDenied("proposal_outside_fixture_scope")
                if not await self._wait(lambda: self.window.still_current(obs), 1):
                    raise SessionDenied("window_or_frame_changed")
                await self._wait(lambda: self.window.apply_fixture(obs, action), 2)
                recorded.append(action.kind)
            raise SessionDenied("session_step_limit")
        finally:
            self._active = False
