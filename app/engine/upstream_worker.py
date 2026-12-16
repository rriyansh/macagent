"""Isolated worker: parse/gate/plan with actual upstream code, synthetic I/O only."""
from __future__ import annotations

import asyncio
import base64
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import socket
import sys
import time


def deny_network(*_args, **_kwargs):
    raise RuntimeError("network disabled in Phase 1 worker")


def main(operation: str, upstream_src: str) -> None:
    source = Path(upstream_src).resolve()
    sys.path[:0] = [str(source), str(Path(__file__).resolve().parent)]
    # No provider other than FakeProvider is loaded on behalf of the user.
    # Also fail closed on outbound sockets or DNS if upstream changes.
    socket.socket.connect = deny_network
    socket.socket.connect_ex = deny_network
    socket.socket.sendto = deny_network
    socket.create_connection = deny_network
    socket.getaddrinfo = deny_network
    import openskydive
    from mock_backend import DEMO_REQUEST, PLANNER_LINES, MockSkydiveBackend
    from openskydive.commands import Command, VERBS, parse_line

    if not Path(openskydive.__file__).resolve().is_relative_to(source / "openskydive"):
        raise RuntimeError("Open Skydive source was not the pinned checkout")
    sink = MockSkydiveBackend()
    if operation == "frame":
        payload = {"jpeg": base64.b64encode(sink.capture_frame()).decode("ascii")}
    elif operation == "commands":
        # This is the upstream grammar, not a set of enabled native actions.
        payload = {"commands": sorted(VERBS)}
    elif operation == "task":
        from openskydive.act.executor import Executor
        from openskydive.brain.loop import Brain, BrainConfig
        from openskydive.capture.ring import FrameRing
        from openskydive.clock import SessionClock
        from openskydive.providers.fake import FakeProvider
        from openskydive.safety.gate import SafetyGate
        from openskydive.types import DisplayGeometry, Frame

        async def task() -> dict:
            started = time.monotonic()
            clock = SessionClock()
            frame = Frame(sink.capture_frame(), 1, 1, clock.now(), display=DisplayGeometry(0, 0, 0, 1, 1, scale=1))
            ring = FrameRing()
            ring.push(frame)
            # Check even control-flow lines (done/wait) for the line-by-line transcript.
            audit_gate = SafetyGate(live=False, platform="macos")
            checks = []
            for index, line in enumerate(PLANNER_LINES):
                command = parse_line(line, width=1, height=1, index=index)
                if not isinstance(command, Command):
                    raise ValueError("invalid fixture")
                verdict = await audit_gate.check(command, frame, context=DEMO_REQUEST)
                sink.calls.append("safety_gate")
                checks.append({"line": line, "verdict": verdict.action})
            result = await Brain(
                provider=FakeProvider("macagent-phase1", script="\n".join(PLANNER_LINES) + "\n"),
                decider=None, ring=ring, executor=Executor(sink, clock, live=False),
                gate=SafetyGate(live=False, platform="macos"), clock=clock,
                telemetry=None, config=BrainConfig(
                    dry_run=True, max_turns=1, max_seconds=5, verify_done=False,
                    replan_check=False, app_response_timeout_s=0, platform="macos", show_events=False,
                ),
                printer=lambda _line: None,
            ).run(DEMO_REQUEST)
            return {
                "commands": checks, "status": result.status,
                "elapsed_ms": round((time.monotonic() - started) * 1000),
                "gate_calls": sink.calls.count("safety_gate"), "input_events_sent": 0,
                "mapped_events": sink.mapped_events,
            }

        with redirect_stdout(StringIO()):
            payload = asyncio.run(task())
    else:
        raise ValueError("unsupported worker request")
    print(json.dumps(payload))


if __name__ == "__main__":
    main(*sys.argv[1:])
