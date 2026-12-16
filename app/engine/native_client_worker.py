"""One local Open Skydive client and one guarded brain session."""
from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app import audit
from app.engine.native_client_policy import CLIENT_PACKETS, PROVIDER, NativePolicy, private_cli


def status(**fields):
    print(json.dumps(fields, ensure_ascii=True), flush=True)


def bounded_reply(text):
    return "".join(c for c in text[:500] if c.isprintable()) if isinstance(text, str) else ""


def guarded_classes(base_session, base_gate, base_sink, verdict, result, policy, owner_task, finished):
    """Add the local approval rules without replacing the upstream planner or executor."""

    class Session(base_session):
        approved = None
        wire_grant = None
        armed_used = False
        owner_task_started = False
        applied_count = 0

        async def create(self, data):
            if not policy.valid_session(data):
                raise ValueError("unexpected native client session scope")
            await super().create({**data, "platform": "macos", "confirmations": True})

        async def receive(self, msg):
            if isinstance(msg, bytes):
                if not msg or msg[0] != 1:
                    raise ValueError("only image frames are permitted")
            else:
                event = json.loads(msg)
                if event.get("type") not in CLIENT_PACKETS:
                    raise ValueError("only one owner task is permitted")
            await super().receive(msg)
            if (not isinstance(msg, bytes) and event["type"] == "ax.elements"
                    and not self.owner_task_started and self.ring.newest() is not None):
                self.owner_task_started = True
                await self.start(owner_task, user=True)

        async def emit(self, kind, **data):
            if kind == "computer.commands":
                grant, self.wire_grant = self.wire_grant, None
                if not policy.check_wire(data.get("cmds"), grant):
                    raise ValueError("native action rejected at dispatch")
            if kind == "say":
                status(guide_reply=bounded_reply(data.get("text")))
            elif (kind == "task.updated" and data.get("origin") == "user"
                  and data.get("state") in ("done", "stopped") and not finished.done()):
                finished.set_result((data["state"], self.applied_count))
            await super().emit(kind, **data)

    class Gate(base_gate):
        async def finalize(self, cmd, upstream):
            rule = policy.classify(cmd)
            if rule == "block" or upstream.action == "deny":
                if policy.permit:
                    audit_row(cmd.verb, False, 0)
                return await super().finalize(cmd, verdict("deny", "blocked by native client policy"))
            if rule == "show":
                return await super().finalize(cmd, upstream)
            if self.s.armed_used:
                return await super().finalize(cmd, verdict("deny", "one reviewed action per session"))
            # Upstream confirmation and deny rules still apply. Never pass an
            # acting command to the sink without an actual client approval.
            checked = await super().finalize(cmd, verdict(
                "confirm", "Review this exact action", upstream.risk,
                upstream.decision_ms, upstream.backend,
            ))
            if checked.action == "allow":
                self.s.approved = cmd
                self.s.armed_used = True
            else:
                audit_row(cmd.verb, False, 0)
            return checked

    class Sink(base_sink):
        async def execute(self, cmd, frame):
            rule = policy.classify(cmd)
            if rule == "block" or (rule == "approve" and self.s.approved is not cmd):
                return result(cmd, error="denied: native approval missing or action blocked")
            if rule == "show":
                return await super().execute(cmd, frame)
            self.s.approved = None  # single use, including failed dispatch
            started = time.monotonic()
            try:
                audit.check_writable()
            except OSError:
                return result(cmd, error="denied: audit unavailable")
            self.s.wire_grant = (self.s.cmd_id, cmd.raw, {"table": cmd.args["table"], "n": cmd.args["el"]})
            ok = False
            try:
                outcome = await super().execute(cmd, frame)
                ok = outcome.error is None
                self.s.applied_count += int(ok)
                return outcome
            finally:
                self.s.wire_grant = None
                audit_row(cmd.verb, ok, (time.monotonic() - started) * 1000)

    run_id = secrets.token_hex(16)

    def audit_row(verb, ok, duration):
        audit.record(
            "skydive.native." + (verb if verb in {"el_press", "el_type"} else "blocked"),
            {}, "medium", ok, duration, "desktop", run_id=run_id,
        )

    return Session, Gate, Sink


async def run(client, policy, task, seconds):
    import websockets.asyncio.server
    import openskydive.server as server_mod
    import openskydive.server.session as session_mod
    from openskydive.act.executor import ExecResult
    from openskydive.config import Config
    from openskydive.providers._http import aclose_all
    from openskydive.safety.gate import Verdict

    if policy.permit:
        audit.check_writable()
    finished = asyncio.get_running_loop().create_future()
    session_class, gate, sink = guarded_classes(
        session_mod.Session, session_mod.WireGate, session_mod.WireSink, Verdict, ExecResult,
        policy, task, finished,
    )
    server_mod.Session = session_class
    session_mod.WireGate = gate
    session_mod.WireSink = sink

    with tempfile.TemporaryDirectory(prefix="skydive-native-") as scratch:
        cfg = Config(
            provider=PROVIDER, decider="local", stt="fake:", dry_run=not policy.permit,
            max_tokens=250, max_turns=6, max_seconds=120, log_sessions=False,
            pointer="", grounder="", live_provider="", data_dir=scratch, runs_dir=scratch,
            base_urls={"ollama": "http://127.0.0.1:11434/v1"}, confirmations=True,
        )
        secret_path = "/v1/" + secrets.token_urlsafe(32)
        hub = server_mod.Hub(cfg)
        admitted = False

        async def handle(ws):
            nonlocal admitted
            if admitted or not hmac.compare_digest(ws.request.path, secret_path):
                await ws.close(1008, "session refused")
                return
            admitted = True
            ws.request.path = "/v1/session"
            await hub.websocket(ws)

        async with websockets.asyncio.server.serve(
            handle, "127.0.0.1", 0, origins=[None], max_size=8 << 20,
        ) as listener:
            port = listener.sockets[0].getsockname()[1]
            child = await asyncio.create_subprocess_exec(
                *private_cli(client, f"ws://127.0.0.1:{port}{secret_path}", policy.mode, policy.target, seconds),
                cwd=scratch, stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            status(mode=policy.mode, target=policy.target, status="waiting", actions_armed=policy.permit)
            wait_child = asyncio.create_task(child.wait())
            try:
                await asyncio.wait({finished, wait_child}, timeout=seconds + 2,
                                   return_when=asyncio.FIRST_COMPLETED)
                if finished.done():
                    state, applied = finished.result()
                    if state == "done" and (not policy.permit or applied == 1):
                        if policy.mode == "guide":
                            await asyncio.sleep(2)
                        status(status="done", approved_commands_acknowledged=applied)
                        return 0
                    status(status="not_completed", approved_commands_acknowledged=applied,
                           error="skydive_native_task_stopped_or_action_not_confirmed")
                    return 1
                status(status="not_completed", error="skydive_native_check_target_permissions_or_task")
                return 1
            finally:
                await aclose_all()
                if child.returncode is None:
                    with contextlib.suppress(ProcessLookupError):
                        child.terminate()
                    try:
                        await asyncio.wait_for(wait_child, 3)
                    except TimeoutError:
                        with contextlib.suppress(ProcessLookupError):
                            child.kill()
                        await child.wait()


def main():
    try:
        if sys.platform != "darwin":
            raise ValueError("unsupported platform")
        source = Path(sys.argv[1]).resolve()
        sys.path.insert(0, str(source))
        import openskydive
        if not Path(openskydive.__file__).resolve().is_relative_to(source / "openskydive"):
            raise ValueError("unexpected upstream")
        job = json.loads(sys.stdin.read(10000))
        return asyncio.run(run(sys.argv[2], NativePolicy(**job["policy"]), job["task"], job["seconds"]))
    except KeyboardInterrupt:
        return 130
    except Exception:
        # No raw prompts, captures, model commands, native output or secrets.
        status(error="skydive_native_worker_failed")
        return 2


if __name__ == "__main__":
    sys.exit(main())
