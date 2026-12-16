"""Run one explicit, offline native FixtureApp smoke task on your own Mac."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys
import time

from .core import Consent, Session, SessionDenied, SessionStopped
from .demo import FakePlanner

TEXT = "Demo"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True, help="Trusted locally built FixtureApp.app")
    parser.add_argument("--sha256", required=True, help="Pinned SHA-256 of this fixture's executable")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--window-id", type=int, help="Exact fixture window ID, not a desktop ID")
    mode.add_argument("--list-windows", action="store_true", help="List verified fixture window IDs without capturing")
    args = parser.parse_args(argv)
    if sys.platform != "darwin" or not sys.stdin.isatty() or not sys.stdout.isatty():
        print(json.dumps({"error": "fixture_requires_interactive_macos"}))
        return 1
    if args.list_windows:
        from .macos_fixture import MacFixturePort
        try:
            ids = MacFixturePort.list_window_ids(bundle=args.bundle, sha256=args.sha256)
        except SessionDenied as exc:
            print(json.dumps({"error": str(exc)}))
            return 1
        print(json.dumps({"fixture_window_ids": ids, "frames_captured": 0}))
        return 0
    print('This checks one FixtureApp window and sets its Search field to "Demo". '
          "No network, microphone, physical mouse events, or other app access.")
    try:
        if input("Type RUN FIXTURE to proceed: ") != "RUN FIXTURE":
            return 2
        print("Focus the approved blank FixtureApp window within five seconds; Ctrl+C cancels.", flush=True)
        time.sleep(5)
        from .macos_fixture import MacFixturePort
        port = MacFixturePort(bundle=args.bundle, sha256=args.sha256, window_id=args.window_id, exact_text=TEXT)
        session = Session(Consent(port.window, "fake", allow_fixture_input=True, exact_text=TEXT),
                          port, FakePlanner())
        actions = asyncio.run(session.run("Focus the fixture search field and type Demo."))
        print(json.dumps({"actions": actions, "backend": "macos-fixture", "network_requests": 0,
                          "verify_visible_field": True}))
        return 0
    except (KeyboardInterrupt, SessionStopped):
        print(json.dumps({"error": "fixture_stopped"}))
        return 130
    except SessionDenied as exc:
        print(json.dumps({"error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
