import json
from pathlib import Path
import subprocess

import httpx
import pytest

from app import desktop_voice, control_rehearsal as rehearsal
from app.desktop_input import InputDeclined, InputError, parse


def test_default_dry_run_never_dispatches():
    actions = [parse(cmd) for cmd in rehearsal.SAMPLE]
    receipt, reason = rehearsal.run_steps(actions, review=lambda *a, **kw: pytest.fail("native dispatch"))
    assert [step.state for step in receipt] == ["preview", "preview"]
    assert reason == ""


@pytest.mark.parametrize("failure", [InputDeclined("no"), InputError("wrong window"), KeyboardInterrupt()])
def test_live_rehearsal_stops_and_never_runs_remaining_steps(failure):
    actions = [parse('type textedit "first"'), parse('key textedit left'), parse('key textedit right')]
    seen = []
    def review(action, *, raise_on_decline):
        assert raise_on_decline is True
        seen.append(action)
        if action.kind == "key":
            raise failure
    receipt, reason = rehearsal.run_steps(actions, live=True, review=review)
    assert seen == actions[:2]
    assert [step.state for step in receipt] == [
        "dispatched", "failed" if type(failure) is InputError else "stopped", "not_run"
    ]
    assert reason


def test_rehearsal_rejects_mixed_app_before_any_action():
    with pytest.raises(InputError, match="one target app"):
        rehearsal.run_steps([parse("move finder 22 33"), parse("move textedit 22 33")], live=True)


def test_plain_command_in_hosted_voice_flow_never_calls_model(monkeypatch):
    monkeypatch.setenv("KILO_API_KEY", "test-only")
    chosen = []
    monkeypatch.setattr(desktop_voice, "review_action", lambda action: chosen.append(action) or "fixture")
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("no provider approval needed"))
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("no network"))) as client:
        desktop_voice.guided_turn(client, desktop_voice.selected_route("kilo"), 'type textedit "Hello"')
    assert chosen == [parse('type textedit "Hello"')]


ROOT = Path(__file__).resolve().parents[1]


def launcher(*args):
    return subprocess.run(
        ["bash", str(ROOT / "run.sh"), *args], check=False, timeout=5, capture_output=True, text=True
    )


def test_doctor_without_setup_reports_without_reading_secrets(monkeypatch):
    monkeypatch.setenv("KILO_API_KEY", "do-not-print-fixture")
    run = launcher("doctor", "--json")
    assert run.returncode == 0
    assert json.loads(run.stdout)["providers"] == "not contacted"
    assert "do-not-print-fixture" not in run.stdout + run.stderr


def test_machine_receipt_redacts_typed_text_and_coordinates():
    run = launcher("rehearse", "--json", "--step", 'type textedit "private sample"',
                   "--step", "click textedit 777 987")
    assert run.returncode == 0
    report = json.loads(run.stdout)
    assert [step["state"] for step in report["steps"]] == ["preview", "preview"]
    assert all(set(step) == {"number", "action", "app", "state", "elapsed_ms"} for step in report["steps"])
    assert "private sample" not in run.stdout
    assert "777" not in run.stdout and "987" not in run.stdout


def test_live_requires_explicit_steps_and_interactive_macos():
    assert launcher("rehearse", "--live").returncode != 0
    assert launcher("rehearse", "--live", "--step", "key notes left").returncode != 0
