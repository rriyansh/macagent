import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from app.engine import skydive_adapter as module
from app.engine.drive_policy import REQUEST, REQUIRED, allowed, missing_permissions
from app.engine.drive_worker import Blocked, focused_target
from app.engine.skydive_adapter import SkydiveAdapter, SkydiveError


def test_live_on_linux_returns_macos_error(monkeypatch):
    monkeypatch.setattr(module.sys, "platform", "linux")
    with pytest.raises(SkydiveError, match="^skydive_requires_macos$"):
        SkydiveAdapter("live").run_task(REQUEST, "live", confirmed=True)


@pytest.fixture
def preview(monkeypatch):
    monkeypatch.setattr(module.sys, "platform", "darwin")
    return SkydiveAdapter("live")


def test_live_without_confirmation_returns_error(preview):
    with pytest.raises(SkydiveError, match="^skydive_live_not_confirmed$"):
        preview.run_task(REQUEST, "live", confirmed=False)


def test_live_without_permissions_returns_error(preview, monkeypatch):
    monkeypatch.setattr(preview, "_invoke_worker", lambda _: {"error": "skydive_requires_permissions"})
    with pytest.raises(SkydiveError, match="^skydive_requires_permissions$"):
        preview.run_task(REQUEST, "live", confirmed=True)


def test_missing_or_unknown_permissions_fail_closed():
    rows = [(name, "ok", "") for name in REQUIRED if name != "Accessibility"]
    assert missing_permissions(rows) == ["Accessibility"]
    assert missing_permissions(rows + [("Accessibility", "unknown", "")]) == ["Accessibility"]
    assert missing_permissions(rows + [("Accessibility", "ok", "")]) == []


def test_explicit_live_cannot_switch_the_flag(monkeypatch):
    with pytest.raises(SkydiveError, match="^skydive_live_flag_required$"):
        SkydiveAdapter("dry_run").run_task(REQUEST, "live", confirmed=True)


@pytest.mark.parametrize("mode", ["background", "guide"])
def test_unsupported_native_modes_send_zero_input(preview, monkeypatch, mode):
    monkeypatch.setattr(preview, "_invoke_worker", lambda *_: pytest.fail("worker must not start"))
    with pytest.raises(SkydiveError, match=f"^skydive_{mode}_requires_upstream_app_client$"):
        preview.run_task(REQUEST, mode, confirmed=True)


@pytest.mark.parametrize("verb,text", [("press", "return"), ("type", "rm -rf /"), ("click", ""), ("open", "Finder")])
def test_dangerous_shell_and_unapproved_actions_refused(verb, text):
    assert not allowed(SimpleNamespace(verb=verb, args={"text": text}))


def test_password_field_blocked_without_reading_any_values():
    requested = []
    metadata = {"AXFocusedUIElement": object(), "AXRole": "AXTextField", "AXSubrole": "AXSecureTextField"}

    def attr(_, name, _out):
        requested.append(name)
        return 0, metadata[name]

    front = SimpleNamespace(bundleIdentifier=lambda: "com.apple.TextEdit", processIdentifier=lambda: 7)
    appkit = SimpleNamespace(NSWorkspace=SimpleNamespace(sharedWorkspace=lambda:
                              SimpleNamespace(frontmostApplication=lambda: front)))
    ax = SimpleNamespace(AXUIElementCreateApplication=lambda pid: pid, AXUIElementCopyAttributeValue=attr)
    quartz = SimpleNamespace(IsSecureEventInputEnabled=lambda: False)
    with pytest.raises(Blocked, match="^skydive_password_field_blocked$"):
        focused_target(appkit, ax, quartz)
    assert requested == ["AXFocusedUIElement", "AXRole", "AXSubrole"]


def test_secure_input_blocks_before_accessibility_inspection():
    with pytest.raises(Blocked, match="^skydive_password_field_blocked$"):
        focused_target(None, None, SimpleNamespace(IsSecureEventInputEnabled=lambda: True))


def test_provider_and_request_do_not_reach_worker(preview, monkeypatch):
    monkeypatch.setattr(preview, "_invoke_worker", lambda _: pytest.fail("worker must not start"))
    with pytest.raises(SkydiveError, match="^skydive_live_practice_request_only$"):
        preview.run_task("private request", "live", confirmed=True)
    monkeypatch.setenv("OPENSKYDIVE_PROVIDER", "openai:remote")
    with pytest.raises(SkydiveError, match="^skydive_live_offline_only$"):
        preview.run_task(REQUEST, "live", confirmed=True)


def test_missing_upstream_returns_typed_error(preview, tmp_path):
    preview.upstream = tmp_path
    with pytest.raises(SkydiveError, match="^skydive_requires_upstream$"):
        preview.run_task(REQUEST, "live", confirmed=True)


def test_mock_worker_contract(preview, monkeypatch):
    def worker(operation):
        assert operation == "drive"
        return {"commands": [{"line": line, "verdict": "allow"} for line in ("type", "done")],
                "elapsed_ms": 1, "input_events_sent": 2, "status": "done"}

    monkeypatch.setattr(preview, "_invoke_worker", worker)
    result = preview.run_task(REQUEST, "live", confirmed=True)
    assert result.input_events_sent == 2
    assert result.gate_calls == 2


def test_real_upstream_drive_pipeline_with_fake_os(tmp_path):
    adapter = SkydiveAdapter("live")
    if not adapter.python.is_file() or not (adapter.upstream / "src/openskydive/__init__.py").is_file():
        if os.getenv("SKYDIVE_REQUIRE_UPSTREAM_TEST") == "1":
            pytest.fail("Pinned integration checkout is required")
        pytest.skip("Optional pinned upstream fixture unavailable")
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [str(adapter.python), "-I", str(Path(__file__).with_name("drive_fixture.py")),
         str(root), str(adapter.upstream / "src"), str(tmp_path)],
        env={"PATH": os.defpath, "HOME": str(tmp_path)}, capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 0, result.stderr


def test_live_launcher_flag_is_not_an_implicit_confirmation():
    if sys.platform != "linux":
        pytest.skip("Linux-specific no-native assertion")
    result = subprocess.run([sys.executable, "-m", "app.engine.skydive_adapter", "--live"],
                            env={**os.environ, "SKYDIVE_ENGINE": "live"}, capture_output=True, text=True)
    assert result.returncode == 2
    assert result.stderr.strip() == '{"error": "skydive_requires_macos"}'
