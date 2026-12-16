import json
import os
from pathlib import Path
import subprocess

import pytest

from app.engine import skydive_adapter as module
from app.engine.mock_backend import PLANNER_LINES
from app.engine.skydive_adapter import SkydiveAdapter, SkydiveError


@pytest.fixture
def adapter():
    engine = SkydiveAdapter("dry_run")
    if not engine.python.is_file() or not (engine.upstream / "src/openskydive/__init__.py").is_file():
        if os.getenv("SKYDIVE_ENGINE") == "dry_run":
            pytest.fail("Dry-run integration requires the pinned upstream checkout and its isolated venv.")
        pytest.skip("Optional pinned dry-run dependencies not installed.")
    return engine


def test_adapter_parses_planner_output(adapter):
    result = adapter.run_task("open Safari")
    assert result.status == "done"
    assert tuple(step.line for step in result.commands) == PLANNER_LINES
    assert result.request == "open Safari"
    assert {"click", "type", "wait", "done"} <= set(adapter.list_commands())


def test_safety_gate_called_per_command(adapter):
    result = adapter.run_task("open Safari")
    assert result.gate_calls == len(PLANNER_LINES)
    assert all(step.verdict in {"allow", "confirm", "deny"} for step in result.commands)


def test_dry_run_sends_zero_input_events(adapter):
    result = adapter.run_task("open Safari")
    assert result.input_events_sent == 0
    assert result.mapped_events > 0
    assert result.backend_used == "mock"


def test_off_mode_returns_typed_error():
    with pytest.raises(SkydiveError, match="^skydive_engine_off$"):
        SkydiveAdapter("off").run_task("open Safari")
    assert SkydiveAdapter("off").capture_frame() is None


def test_health_reports_backend_correctly():
    assert SkydiveAdapter("dry_run").health()["backend_used"] == "mock"
    assert SkydiveAdapter("off").health()["backend_used"] is None
    assert SkydiveAdapter("live").health()["live_supported"] is False


def test_mock_frame_is_valid_jpeg(adapter):
    image = adapter.capture_frame()
    assert image is not None and image.startswith(b"\xff\xd8") and image.endswith(b"\xff\xd9")
    output = subprocess.check_output(
        [str(adapter.python), "-I", "-c",
         "import sys,io; from PIL import Image; im=Image.open(io.BytesIO(sys.stdin.buffer.read())); "
         "print(im.format, im.size, im.convert('RGB').getpixel((0,0)))"],
        input=image,
    )
    assert output.strip() == b"JPEG (1, 1) (255, 255, 255)"


def test_live_on_linux_returns_macos_error(monkeypatch):
    monkeypatch.setattr(module.sys, "platform", "linux")
    with pytest.raises(SkydiveError, match="^skydive_requires_macos_with_permissions$"):
        SkydiveAdapter("live").run_task("open Safari", mode="live")
    with pytest.raises(SkydiveError, match="^skydive_requires_macos_with_permissions$"):
        SkydiveAdapter("dry_run").run_task("open Safari", mode="background")


def test_live_is_disabled_even_on_macos(monkeypatch):
    monkeypatch.setattr(module.sys, "platform", "darwin")
    with pytest.raises(SkydiveError, match="^skydive_phase1_dry_run_only$"):
        SkydiveAdapter("live").run_task("open Safari", mode="live")


def test_no_private_request_or_cloud_provider_reaches_worker(monkeypatch):
    engine = SkydiveAdapter("dry_run")
    monkeypatch.setattr(engine, "_worker", lambda _: pytest.fail("must not start worker"))
    with pytest.raises(SkydiveError, match="^skydive_phase1_demo_request_only$"):
        engine.run_task("my private request")
    monkeypatch.setenv("OPENSKYDIVE_PROVIDER", "openai:some-model")
    with pytest.raises(SkydiveError, match="^skydive_phase1_fake_provider_required$"):
        engine.run_task("open Safari")


def test_launcher_route_is_end_to_end(adapter):
    root = Path(__file__).resolve().parents[2]
    proc = subprocess.run(
        ["bash", str(root / "run.sh")], cwd=root, capture_output=True, text=True, check=True, timeout=20,
        env={**os.environ, "SKYDIVE_ENGINE": "dry_run", "OPENSKYDIVE_PROVIDER": "fake:",
             "SKYDIVE_PYTHON": str(adapter.python), "SKYDIVE_UPSTREAM_DIR": str(adapter.upstream)},
    )
    data = json.loads(proc.stdout)
    assert data["backend_used"] == "mock" and data["input_events_sent"] == 0
