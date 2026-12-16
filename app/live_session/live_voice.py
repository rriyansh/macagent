"""Bounded in-memory transcript input; deliberately no microphone or executor."""

import asyncio
import os
from collections.abc import AsyncIterable, Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum

MAX_INPUT_CHARS = 1024
MAX_TRANSCRIPT_EVENTS = 64
MAX_IN_FLIGHT = 2


class InputMode(str, Enum):
    TEXT = "text"
    VOICE = "voice"


@dataclass(frozen=True)
class Transcript:
    """A replacement hypothesis for the current utterance, not a text delta."""

    text: str = field(repr=False)
    final: bool = False


@dataclass(frozen=True)
class InputState:
    mode: InputMode
    generation: int
    status: str


class LiveInputSession:
    """Own one scoped session. Planner must only propose, never dispatch actions.

    Partial speech invalidates existing work immediately but does not call the
    planner. Pass only synthetic or consented final text to the injected planner.
    A returned proposal is not authorization to execute.
    """

    def __init__(self, planner: Callable[[str], Awaitable[object]], *, voice_enabled: bool | None = None):
        self._planner = planner
        self._voice_enabled = (
            os.getenv("SKYDIVE_VOICE", "off") == "on"
            if voice_enabled is None
            else voice_enabled
        )
        self._mode = InputMode.TEXT
        self._generation = 0
        self._source_epoch = 0
        self._status = "idle"
        self._tasks: set[asyncio.Task[None]] = set()
        self._cancelled: set[asyncio.Task[None]] = set()
        self._result: object = None

    @property
    def state(self) -> InputState:
        return InputState(self._mode, self._generation, self._status)

    def _invalidate(self, status: str) -> None:
        self._generation += 1
        self._status = status
        self._result = None
        for task in self._tasks - self._cancelled:
            if not task.done():
                self._cancelled.add(task)
                task.cancel()

    def stop(self) -> None:
        self._source_epoch += 1
        self._invalidate("stopped")

    def select(self, mode: InputMode) -> None:
        mode = InputMode(mode)
        if mode is InputMode.VOICE and not self._voice_enabled:
            raise RuntimeError("Voice input is disabled")
        self._source_epoch += 1
        self._invalidate("idle")
        self._mode = mode

    def _submit(self, text: str, *, final: bool) -> None:
        self._invalidate("planning" if final else "listening")
        if not isinstance(text, str) or len(text) > MAX_INPUT_CHARS or not text.strip():
            self._status = "invalid_input"
            raise ValueError("Input must contain 1 to 1024 characters")
        if not final:
            return
        if sum(not task.done() for task in self._tasks) >= MAX_IN_FLIGHT:
            self._status = "busy"
            return
        generation = self._generation

        async def plan() -> None:
            try:
                proposal = await self._planner(text)
            except asyncio.CancelledError:
                return
            except Exception:
                if generation == self._generation:
                    self._status = "planner_failed"
                return
            if generation == self._generation:
                self._result = proposal
                self._status = "ready"

        task = asyncio.create_task(plan())
        self._tasks.add(task)

        def discard(done: asyncio.Task[None]) -> None:
            self._tasks.discard(done)
            self._cancelled.discard(done)

        task.add_done_callback(discard)

    def submit_text(self, text: str) -> None:
        if self._mode is not InputMode.TEXT:
            raise RuntimeError("Select text input first")
        self._submit(text, final=True)

    async def consume_voice(self, source: AsyncIterable[Transcript]) -> None:
        if self._mode is not InputMode.VOICE:
            raise RuntimeError("Select voice input first")
        self._source_epoch += 1
        epoch = self._source_epoch
        self._invalidate("listening")
        try:
            count = 0
            async for event in source:
                if epoch != self._source_epoch:
                    return
                count += 1
                if count > MAX_TRANSCRIPT_EVENTS:
                    self._invalidate("transcript_limit")
                    return
                if not isinstance(event, Transcript) or type(event.final) is not bool:
                    self._invalidate("invalid_input")
                    return
                self._submit(event.text, final=event.final)
        except asyncio.CancelledError:
            if epoch == self._source_epoch:
                self.stop()
            raise
        except Exception:
            if epoch == self._source_epoch and self._status != "invalid_input":
                self._invalidate("source_failed")

    def take_proposal(self, generation: int) -> object:
        """Read once, only for the latest final input, with no action execution."""
        if generation != self._generation or self._status != "ready":
            raise RuntimeError("No current proposal")
        proposal = self._result
        self._result = None
        self._status = "consumed"
        return proposal
