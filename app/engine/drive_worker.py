"""Isolated native practice worker. No screenshot, credentials, remote I/O or user text."""
from __future__ import annotations

import asyncio
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import socket
import sys
from time import perf_counter
from uuid import uuid4


class Blocked(Exception):
    """A fixed, non-sensitive failure code."""


def focused_target(appkit, ax, quartz) -> int:
    """Inspect focus metadata only. Never request AXValue, titles, or screen pixels."""
    try:
        if quartz.IsSecureEventInputEnabled():
            raise Blocked("skydive_password_field_blocked")
        front = appkit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if front is None or front.bundleIdentifier() != "com.apple.TextEdit":
            raise Blocked("skydive_requires_textedit")
        pid = int(front.processIdentifier())
        app = ax.AXUIElementCreateApplication(pid)
        code, elem = ax.AXUIElementCopyAttributeValue(app, "AXFocusedUIElement", None)
        if code != 0 or elem is None:
            raise Blocked("skydive_requires_textedit")
        role_status, role = ax.AXUIElementCopyAttributeValue(elem, "AXRole", None)
        sub_status, subrole = ax.AXUIElementCopyAttributeValue(elem, "AXSubrole", None)
        if role == "AXSecureTextField" or subrole == "AXSecureTextField":
            raise Blocked("skydive_password_field_blocked")
        if (pid <= 0 or role_status != 0 or role != "AXTextArea"
                or sub_status not in {0, -25205, -25212}
                or subrole not in {None, "", "AXStandardTextArea", "AXUnknown"}):
            raise Blocked("skydive_requires_textedit")
        return pid
    except Blocked:
        raise
    except Exception:
        raise Blocked("skydive_requires_textedit") from None


def deny_network(*_args, **_kwargs):
    raise RuntimeError("network disabled")


async def practice(source: Path) -> dict:
    # Use the same restrictions as the separate dry-run worker.
    socket.socket.connect = deny_network
    socket.socket.connect_ex = deny_network
    socket.socket.sendto = deny_network
    socket.create_connection = deny_network
    socket.getaddrinfo = deny_network
    try:
        import openskydive
        from openskydive.act.executor import Executor
        from openskydive.act.interrupt import UserInputMonitor
        from openskydive.act.quartz import QuartzBackend
        from openskydive.brain.loop import Brain, BrainConfig
        from openskydive.capture.ring import FrameRing
        from openskydive.cli import _perm_checks_macos
        from openskydive.clock import SessionClock
        from openskydive.providers.fake import FakeProvider
        from openskydive.safety import KillSwitch, SafetyGate
        from openskydive.safety.gate import Verdict
        from openskydive.types import DisplayGeometry, Frame
    except ImportError:
        raise Blocked("skydive_requires_upstream") from None

    from app import audit
    from app.engine.drive_policy import PLAN, REQUEST, TEXT, allowed
    from app.engine.permission_preflight import permission_preflight
    from app.engine.mock_backend import MockSkydiveBackend

    if not Path(openskydive.__file__).resolve().is_relative_to(source / "openskydive"):
        raise Blocked("skydive_requires_upstream")
    _, error = permission_preflight(_perm_checks_macos(), "drive", log=True)
    if error:
        raise Blocked(error)
    import AppKit
    import ApplicationServices
    import Quartz
    try:
        # Secure input is a Carbon API, not exposed on every PyObjC build.
        import ctypes
        carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        secure = carbon.IsSecureEventInputEnabled
        secure.argtypes = []
        secure.restype = ctypes.c_bool
    except (OSError, AttributeError):
        raise Blocked("skydive_requires_permissions") from None

    class SecureInput:
        IsSecureEventInputEnabled = staticmethod(secure)

    def focus():
        return focused_target(AppKit, ApplicationServices, SecureInput)

    pid = focus()
    try:
        audit.check_writable()
    except OSError:
        raise Blocked("skydive_audit_unavailable") from None

    clock = SessionClock()
    ring = FrameRing()
    ring.push(Frame(MockSkydiveBackend().capture_frame(), 1, 1, clock.now(),
                    display=DisplayGeometry(0, 0, 0, 1, 1, scale=1)))
    stop = KillSwitch()
    events = 0
    rows = []
    run_id = uuid4().hex
    started = perf_counter()

    class PinnedTargetBackend(QuartzBackend):
        def post(self, event):
            if event.kind != "unicode" or event.text != TEXT or event.flags:
                raise Blocked("skydive_input_unverified")
            super().post(event)

        def _post(self, event, flags):
            nonlocal events
            # A matching target PID is required just before each key event.
            if stop.stopped or monitor.user_events:
                raise Blocked("skydive_input_interrupted")
            if focus() != pid:
                raise Blocked("skydive_requires_textedit")
            if monitor.user_events or stop.stopped:
                raise Blocked("skydive_input_interrupted")
            self.Q.CGEventSetFlags(event, flags)
            self._tag(event)
            self.Q.CGEventPostToPid(pid, event)
            events += 1

    class Gate(SafetyGate):
        async def finalize(self, command, verdict):
            # Upstream runs first. The local wrapper can only *reduce* permission.
            checked = await super().finalize(command, verdict)
            if checked.action != "allow" or not allowed(command):
                audit.record("skydive.refused", {}, "medium", False, 0, "desktop", run_id=run_id)
                return Verdict("deny", "outside the approved TextEdit practice action")
            return checked

    class AuditedExecutor(Executor):
        async def execute(self, command, frame):
            t0 = perf_counter()
            ok = False
            try:
                if not allowed(command):
                    raise Blocked("skydive_input_unverified")
                if command.verb == "type":
                    # Fail before native writes when the audit sink isn't available.
                    audit.check_writable()
                outcome = await super().execute(command, frame)
                ok = outcome.error is None
                rows.append({"line": command.verb, "verdict": "allow",
                             "elapsed_ms": round((perf_counter() - t0) * 1000, 1)})
                return outcome
            finally:
                audit.record("skydive." + (command.verb if allowed(command) else "refused"),
                             {}, "low" if command.verb == "done" else "medium", ok,
                             (perf_counter() - t0) * 1000, "desktop", run_id=run_id)

    brain = Brain(
        provider=FakeProvider("macagent-drive-practice", script=PLAN), decider=None,
        ring=ring, executor=AuditedExecutor(PinnedTargetBackend(), clock, stop, live=True),
        gate=Gate(live=True, confirmations=True, platform="macos"),
        clock=clock, killswitch=stop, telemetry=None, printer=lambda _: None,
        config=BrainConfig(dry_run=False, max_turns=1, max_seconds=4,
                           verify_done=False, replan_check=False, app_response_timeout_s=0,
                           platform="macos", show_events=False),
    )
    loop = asyncio.get_running_loop()
    monitor = UserInputMonitor(stop, on_user_input=lambda _: loop.call_soon_threadsafe(brain.interrupt)).start()
    try:
        if monitor.error:
            raise Blocked("skydive_requires_permissions")
        result = await brain.run(REQUEST)
    finally:
        monitor.stop()
    if stop.stopped or monitor.user_events:
        raise Blocked("skydive_input_interrupted")
    if result.status != "done" or events != 2:
        raise Blocked("skydive_input_unverified")
    return {"commands": rows, "status": result.status, "input_events_sent": events,
            "elapsed_ms": round((perf_counter() - started) * 1000)}


def main(operation: str, upstream_src: str) -> None:
    source = Path(upstream_src).resolve()
    sys.path[:0] = [str(source), str(Path(__file__).resolve().parents[2])]
    try:
        if operation != "drive" or sys.platform != "darwin":
            raise Blocked("skydive_requires_permissions")
        with redirect_stdout(StringIO()):
            result = asyncio.run(practice(source))
    except Blocked as exc:
        result = {"error": str(exc)}
    except OSError:
        result = {"error": "skydive_audit_unavailable"}
    except Exception:
        # Never expose subprocess exception text, request data or native metadata.
        result = {"error": "skydive_input_unverified"}
    print(json.dumps(result))


if __name__ == "__main__":
    main(*sys.argv[1:])
