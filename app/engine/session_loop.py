"""Real-time session loop: capture -> voice partials -> planner ->
safety -> approval/countdown -> target-checked dispatch -> audit,
with overlay rendering, non-focus-stealing panel, and unified stop.

Planner transport: OpenAI/OpenAI-compatible providers use the
Responses API (streaming tool calls); Ollama uses its native /api/chat
with tool calling and streaming. Transports are injectable; the real
ones use httpx lazily so engine tests stay importable without it.
Runtime-verified on Linux mocks, unverified on real Mac.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import time
from dataclasses import dataclass, field

from . import overlay as overlay_mod
from .session_controller import SessionController
from .unified_stop import DoubleEscListener, StopManager

MAX_WIDTH, MAX_HEIGHT, JPEG_QUALITY = 1280, 720, 60
MIN_FPS, MAX_FPS = 1.0, 5.0
DISCONNECT_STOP_MS = 500


@dataclass
class Frame:
    jpeg: bytes
    width: int
    height: int
    quality: int = JPEG_QUALITY

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.jpeg).hexdigest()


def downscale_spec(width: int, height: int) -> tuple[int, int]:
    scale = min(1.0, MAX_WIDTH / max(width, 1), MAX_HEIGHT / max(height, 1))
    return max(1, int(width * scale)), max(1, int(height * scale))


class CaptureLoop:
    """Change-gated 1-5 fps capture; stops <=500ms after disconnect."""

    def __init__(self, source, fps: float = 2.0, sleep=None, clock=None):
        self._source = source
        self.fps = min(MAX_FPS, max(MIN_FPS, fps))
        self._sleep = sleep or asyncio.sleep
        self._clock = clock or time.monotonic
        self._last_digest: str | None = None
        self.disconnected = asyncio.Event()
        self.stopped_at: float | None = None

    def disconnect(self) -> None:
        self.disconnected.set()

    async def next_frame(self) -> Frame | None:
        while not self.disconnected.is_set():
            raw = await self._source()
            width, height = downscale_spec(raw.width, raw.height)
            frame = Frame(raw.jpeg, width, height, JPEG_QUALITY)
            if frame.digest == self._last_digest:
                await self._sleep(1.0 / self.fps)
                continue  # change-gated: unchanged frame not emitted
            self._last_digest = frame.digest
            return frame
        self.stopped_at = self._clock()
        return None

    async def run(self, on_frame) -> None:
        while not self.disconnected.is_set():
            frame_task = asyncio.create_task(self.next_frame())
            disconnect_task = asyncio.create_task(self.disconnected.wait())
            done, pending = await asyncio.wait(
                {frame_task, disconnect_task},
                timeout=DISCONNECT_STOP_MS / 1000,
                return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            if disconnect_task in done:
                self.stopped_at = self._clock()
                return
            frame = frame_task.result() if frame_task in done else None
            if frame is not None:
                await on_frame(frame)


@dataclass
class ToolCall:
    action: str
    args: dict = field(default_factory=dict)
    overlay_shape: object | None = None


class ResponsesPlanner:
    """OpenAI / OpenAI-compatible via Responses API streaming tools."""

    def __init__(self, model: str, api_key: str, transport=None,
                 base_url: str = "https://api.openai.com/v1"):
        self.model, self.api_key = model, api_key
        self.base_url = base_url.rstrip("/")
        self._transport = transport or self._httpx_post

    async def _httpx_post(self, url, payload, headers):
        import httpx
        async with httpx.AsyncClient(timeout=60, trust_env=False) as client:
            async with client.stream("POST", url, json=payload,
                                     headers=headers) as resp:
                resp.raise_for_status()
                return [line async for line in resp.aiter_lines() if line]

    def payload(self, instruction: str, frame: Frame) -> dict:
        return {"model": self.model, "stream": True, "store": False,
                "input": instruction,
                "tools": [{"type": "function", "name": "dispatch_action",
                           "parameters": {"type": "object"}}]}

    async def plan(self, instruction: str, frame: Frame) -> ToolCall:
        lines = await self._transport(
            self.base_url + "/responses", self.payload(instruction, frame),
            {"Authorization": "Bearer " + self.api_key})
        return _parse_tool_call(lines)


class OllamaPlanner:
    """Ollama native /api/chat with tool calling and streaming."""

    def __init__(self, model: str, transport=None,
                 base_url: str = "http://localhost:11434"):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self._transport = transport or self._httpx_post

    async def _httpx_post(self, url, payload, headers):
        import httpx
        async with httpx.AsyncClient(timeout=60, trust_env=False) as client:
            async with client.stream("POST", url, json=payload) as resp:
                resp.raise_for_status()
                return [line async for line in resp.aiter_lines() if line]

    def payload(self, instruction: str, frame: Frame) -> dict:
        return {"model": self.model, "stream": True,
                "messages": [{"role": "user", "content": instruction}],
                "tools": [{"type": "function",
                           "function": {"name": "dispatch_action"}}]}

    async def plan(self, instruction: str, frame: Frame) -> ToolCall:
        lines = await self._transport(
            self.base_url + "/api/chat", self.payload(instruction, frame), {})
        return _parse_tool_call(lines)


def _parse_tool_call(lines) -> ToolCall:
    import json
    for line in lines:
        text = line[5:].strip() if isinstance(line, str) and line.startswith("data:") else line
        try:
            data = json.loads(text) if isinstance(text, str) else text
        except ValueError:
            continue
        call = (data.get("tool_call") or data.get("message", {}).get("tool_calls", [{}])[0]
                if isinstance(data, dict) else None)
        if isinstance(call, dict) and call.get("action"):
            return ToolCall(call["action"], call.get("args", {}),
                            call.get("overlay_shape"))
        if isinstance(data, dict) and data.get("action"):
            return ToolCall(data["action"], data.get("args", {}),
                            data.get("overlay_shape"))
    return ToolCall("done", {})


def planner_for_provider(provider: dict, transport=None):
    mode = provider.get("mode")
    if mode == "local":
        return OllamaPlanner(provider.get("model", ""), transport,
                             provider.get("base_url", "http://localhost:11434"))
    # api_key / chatgpt plan both speak Responses API shape here.
    return ResponsesPlanner(provider.get("model", "gpt-5"),
                            provider.get("api_key", ""), transport)


class RealtimeSession:
    def __init__(self, controller: SessionController, capture: CaptureLoop,
                 planner, voice_partials=None, panel=None, audit=None):
        self.controller = controller
        self.capture = capture
        self.planner = planner
        self.voice_partials = voice_partials
        self.panel = panel
        self._audit = audit
        self.events: list[str] = []
        self.stop_manager = StopManager(controller.session_id)
        self.stop_manager.register_callback(self._on_stop)
        self.esc_listener = DoubleEscListener(self.stop_manager)

    def _on_stop(self) -> None:
        self.events.append("stop")
        self.controller.running = False
        self.capture.disconnect()

    def stop(self, source: str = "button") -> None:
        self.stop_manager.request_stop(source)

    async def run_cycle(self, instruction: str = "", approved: bool = True):
        """One frame -> partial -> plan -> safety/approval -> dispatch
        -> overlay -> audit, each stage exactly once, in order."""
        frame = await self.capture.next_frame()
        if frame is None:
            return None
        self.events.append("frame")
        self.controller.on_frame()
        text = instruction
        if os.getenv("SKYDIVE_VOICE", "off") == "on" and self.voice_partials is not None:
            # Partial transcript feeds planner before sentence ends.
            text = await self.voice_partials.__anext__()
            self.events.append("partial_transcript")
        tool = await self.planner.plan(text, frame)
        self.events.append("plan")
        self.controller.set_mode("act")
        result = await self.controller.act(tool.action, tool.args,
                                           approved=approved)
        self.events.append("dispatch")
        shape = tool.overlay_shape or overlay_mod.create_circle(100, 100, 20)
        if isinstance(shape, dict):
            shape = overlay_mod.Shape(
                id=shape.get("id", "s"), type=overlay_mod.ShapeType(shape["type"]),
                x=shape["x"], y=shape["y"], width=shape["width"],
                height=shape["height"])
        self.controller.overlay.add_shape(shape)
        self.events.append("overlay")
        if self._audit is not None:
            self._audit(tool.action, True)
        self.events.append("audit")
        self.controller.tick_usage()
        return result
