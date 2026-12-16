"""Local control previews and readiness checks without starting a server."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import importlib.util
import json
from pathlib import Path
import platform
import shutil
import sys
import time

from .desktop_input import Action, InputDeclined, InputError, MacInput, parse, review_action


SAMPLE = ('type textedit "Hello from Mac Agent"', 'key textedit left')
BRIDGES = ("ApplicationServices", "AppKit", "Quartz")


@dataclass(frozen=True)
class Step:
    number: int
    action: str
    app: str
    state: str
    elapsed_ms: int


def run_steps(actions: list[Action], *, live: bool = False, review=review_action) -> tuple[list[Step], str]:
    if not 1 <= len(actions) <= 5:
        raise InputError("Rehearse between one and five explicit actions.")
    if len({a.app for a in actions}) != 1:
        raise InputError("Keep a rehearsal within one target app.")
    steps = []
    reason = ""
    for number, action in enumerate(actions, 1):
        started = time.monotonic()
        state = "preview"
        if live:
            try:
                review(action, raise_on_decline=True)
                state = "dispatched"
            except (KeyboardInterrupt, EOFError, InputDeclined):
                state, reason = "stopped", "Cancelled. No later steps ran."
            except InputError as exc:
                state, reason = "failed", str(exc)
        steps.append(Step(number, action.kind, action.app, state, round((time.monotonic() - started) * 1000)))
        if state in {"stopped", "failed"}:
            for skipped, rest in enumerate(actions[number:], number + 1):
                steps.append(Step(skipped, rest.kind, rest.app, "not_run", 0))
            break
    return steps, reason


def doctor(root: Path) -> dict[str, str]:
    mac = sys.platform == "darwin"
    bridges = all(importlib.util.find_spec(name) is not None for name in BRIDGES)
    accessibility = "not checked"
    if mac and bridges:
        try:
            MacInput().check_permission()
            accessibility = "granted to this launcher"
        except InputError:
            accessibility = "not granted or bridge unavailable"
    return {
        "platform": f"{platform.system()} / {platform.machine()}",
        "python_3_12": "ready" if sys.version_info >= (3, 12) else "install Python 3.12 for Mac Agent",
        "virtualenv": "present" if (root / ".venv" / "bin" / "python").is_file() else "missing",
        "dotenv": "present" if (root / ".env").is_file() else "missing",
        "native_input": "bridge modules present" if mac and bridges else "requires macOS and the PyObjC bridges",
        "accessibility": accessibility,
        "ffmpeg": "found" if shutil.which("ffmpeg") else "not found",
        "whisper_cli": "found" if shutil.which("whisper-cli") else "not found",
        "screen_recording": "requires a manual permission and capture check",
        "providers": "not contacted",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    inspect = commands.add_parser("doctor")
    inspect.add_argument("--json", action="store_true")
    rehearsal = commands.add_parser("rehearse")
    rehearsal.add_argument("--step", action="append", default=[], metavar="ACTION")
    rehearsal.add_argument("--live", action="store_true", help="ask separately before every specified native action")
    rehearsal.add_argument("--json", action="store_true", help="print a redacted dry-run receipt")
    args = parser.parse_args()
    if args.mode == "doctor":
        result = doctor(Path(__file__).resolve().parents[1])
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            for key, value in result.items():
                print(f"{key}: {value}")
        return 0
    if args.live and (not args.step or args.json or sys.platform != "darwin" or not sys.stdin.isatty()):
        parser.error("--live requires explicit --step commands and an interactive macOS Terminal; no --json")
    try:
        if len(args.step) > 5:
            raise InputError("Use no more than five actions.")
        actions = [parse(command) for command in (args.step or SAMPLE)]
        steps, reason = run_steps(actions, live=args.live)
    except InputError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"mode": "dry-run", "steps": [asdict(step) for step in steps]}, ensure_ascii=False))
    else:
        print("Local walkthrough" if args.live else "Dry run: no input sent and no provider contacted.")
        for step, action in zip(steps, actions):
            detail = f"{step.action} in {step.app}" if args.live else action.describe()
            print(f"{step.number}. {step.state}: {detail} ({step.elapsed_ms} ms)")
        if reason:
            print(reason, file=sys.stderr)
    return 1 if reason else 0


if __name__ == "__main__":
    sys.exit(main())
