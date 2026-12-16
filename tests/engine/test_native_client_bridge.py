from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace as Obj

import pytest

from app.engine import native_client_worker as worker
from app.engine.native_client import main, required_permissions
from app.engine.native_client_policy import NativePolicy, private_cli

APP = "ai.openskydive.fixture"


def command(verb="el_press", *, role="AXButton", title="Search", text=None, **metadata):
    line = 'press #1' if text is None else f'type #1 "{text}"'
    return Obj(verb=verb, raw=line,
               args={"element": {"role": role, "title": title, **metadata}, "el": 1, "table": "t1", "text": text})


def packet(line, mode, **kw):
    return [{"line": line, "mode": mode, "cmd_id": "a1", **kw}]


def test_pinned_swift_handshake_defaults_confirmations_to_on():
    policy = NativePolicy("guide", APP)
    data = {"mode": "guide", "target_app": APP, "drive_consent": False, "capture": "app"}
    assert policy.valid_session(data)
    assert not policy.valid_session({**data, "mode": "drive"})
    assert not policy.valid_session({**data, "target_app": "com.apple.finder"})
    assert not policy.valid_session({**data, "capture": "screen"})
    assert not policy.valid_session({**data, "confirmations": False})


def test_guide_and_unarmed_sessions_cannot_click_or_type():
    for mode in ("guide", "drive", "background"):
        p = NativePolicy(mode, APP)
        assert p.classify(command()) == "block"
        assert not p.check_wire(packet("press #1", mode), None)
        assert not p.check_wire(packet('type "a"', mode), None)
        assert p.check_wire(packet('point #1 "Search"', mode), None)


def test_scope_uses_selected_role_label_and_exact_text():
    p = NativePolicy("background", APP, True, "Search", "Query", "Books")
    assert p.classify(command()) == "approve"
    assert p.classify(command(title="Send")) == "block"
    assert p.classify(command(title="Search", enabled=False)) == "block"
    assert p.classify(command(title="Search", secure=True)) == "block"
    assert p.classify(command(verb="el_type", role="AXTextField", title="Query", text="Books")) == "approve"
    assert p.classify(command(verb="el_type", role="AXSecureTextField", title="Query", text="Books")) == "block"
    assert p.classify(command(verb="el_type", role="AXTextField", title="Query", text="Other")) == "block"
    for verb in ("open", "copy", "press", "hold", "release", "drag", "scroll", "click"):
        assert p.classify(command(verb=verb)) == "block"


def test_wire_check_requires_exact_one_time_scope_and_mode():
    p = NativePolicy("drive", APP, True, button="Search")
    el = {"table": "t1", "n": 1}
    allowed = packet("press #1", "drive", element=el)
    grant = ("a1", "press #1", el)
    assert p.check_wire(allowed, grant)
    assert not p.check_wire(allowed, None)
    assert not p.check_wire(allowed * 2, grant)
    assert not p.check_wire(packet("press #1", "background", element=el), grant)
    assert not p.check_wire(packet("press #1", "drive", element={"table": "t2", "n": 1}), grant)
    assert not p.check_wire(packet("press #1\nopen Safari", "drive", element=el), grant)
    assert not p.check_wire(packet('open "Safari"', "drive"), grant)


def test_protected_bundle_and_implicit_consent_refused():
    with pytest.raises(ValueError):
        NativePolicy("guide", "com.apple.Terminal")
    with pytest.raises(ValueError):
        NativePolicy("drive", APP, button="Search")
    with pytest.raises(ValueError):
        NativePolicy("drive", APP, True, button="Delete")
    with pytest.raises(ValueError):
        NativePolicy("guide", APP, True, button="Search")


def test_native_arguments_never_enable_cloud_voice_capture_screen_or_autoapprove():
    args = private_cli("/client", "ws://127.0.0.1:1/v1/secret", "drive", APP, 150)
    assert ("--capture", "app") == tuple(args[args.index("--capture"):args.index("--capture") + 2])
    assert "--confirm" not in args and "--live" not in args and "--speak" not in args
    assert "--drive-consent" in args
    assert "--drive-consent" not in private_cli("/client", "ws://127.0.0.1:1/v1/a", "guide", APP, 60)


def test_failed_permissions_do_not_fall_back():
    guide = "ok  Screen Recording\nok  Accessibility\nMISS Post events\nMISS Listen to input"
    assert required_permissions(guide, "guide")
    assert not required_permissions(guide, "drive")
    assert not required_permissions(guide, "background")
    assert required_permissions("ok  Screen Recording\nok  Accessibility\nok  Post events\nok  Listen to input  (note)", "drive")


def test_gate_confirmation_required_and_consumed_at_the_wire(monkeypatch):
    rows = []
    monkeypatch.setattr(worker.audit, "record", lambda *a, **k: rows.append(a))
    monkeypatch.setattr(worker.audit, "check_writable", lambda: None)

    class BaseSession:
        cmd_id = "a1"
        async def emit(self, kind, **data):
            return data
        async def receive(self, msg):
            return None

    class BaseGate:
        confirm = False
        def __init__(self, s):
            self.s = s
        async def finalize(self, cmd, v):
            if v.action == "confirm":
                return make_v("allow" if self.confirm else "deny")
            return v

    class BaseSink:
        def __init__(self, s):
            self.s = s
        async def execute(self, cmd, frame):
            data = packet(cmd.raw, "drive", element={"table": "t1", "n": 1})
            await self.s.emit("computer.commands", cmds=data)
            return Obj(error=None)

    def make_v(action, reason="", risk=None, decision_ms=None, backend=""):
        return Obj(action=action, reason=reason, risk=risk, decision_ms=decision_ms, backend=backend)

    async def test():
        p = NativePolicy("drive", APP, True, button="Search")
        session, gate, sink = worker.guarded_classes(
            BaseSession, BaseGate, BaseSink, make_v,
            lambda _, error: Obj(error=error), p, "Search for test", asyncio.Future(),
        )
        s = session()
        g = gate(s)
        ex = sink(s)
        c = command()
        assert (await g.finalize(c, make_v("deny"))).action == "deny"
        assert (await g.finalize(c, make_v("allow"))).action == "deny"
        assert (await ex.execute(c, None)).error is not None
        with pytest.raises(ValueError, match="dispatch"):
            await s.emit("computer.commands", cmds=packet(c.raw, "drive"))
        with pytest.raises(ValueError, match="image"):
            await s.receive(b"\x02audio")
        with pytest.raises(ValueError, match="one owner task"):
            await s.receive(json.dumps({"type": "live.start", "data": {}}))
        g.confirm = True
        assert (await g.finalize(c, make_v("allow"))).action == "allow"
        assert (await ex.execute(c, None)).error is None
        assert (await ex.execute(c, None)).error is not None
        assert (await g.finalize(c, make_v("allow"))).action == "deny"

    asyncio.run(test())
    assert all(row[1] == {} for row in rows)
    assert sum(row[3] is True for row in rows) == 1


def test_real_pinned_brain_loopback_with_mock_native_subprocess(tmp_path):
    import os
    from pathlib import Path
    import subprocess
    from app.engine.skydive_adapter import SkydiveAdapter

    adapter = SkydiveAdapter()
    src = adapter.upstream / "src"
    if not adapter.python.is_file() or not (src / "openskydive/__init__.py").is_file():
        if os.getenv("SKYDIVE_REQUIRE_UPSTREAM_TEST") == "1":
            pytest.fail("Pinned IPC dependencies required")
        pytest.skip("Optional pinned IPC dependencies unavailable")
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [str(adapter.python), "-I", str(Path(__file__).with_name("native_client_ipc_fixture.py")),
         str(src.resolve()), str(tmp_path), str(root)], timeout=16,
        env={"PATH": os.defpath, "HOME": str(tmp_path)}, capture_output=True, text=True,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)


def test_read_only_task_cannot_arm_background(monkeypatch, capsys):
    import sys
    monkeypatch.setattr(sys, "argv", [
        "native_client", "--mode", "background", "--target", APP,
        "--client", "/not/run", "--client-sha256", "ignored", "--apply",
        "--allow-button", "Search", "--task", "Read-only task. Do not click.",
    ])
    assert main() == 2
    assert "skydive_native_read_only_conflict_use_guide" in capsys.readouterr().err
