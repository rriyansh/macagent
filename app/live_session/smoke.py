"""Run one explicit, offline-by-default native FixtureApp smoke task on your own Mac."""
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
KEYCHAIN_SERVICE = "dev.macagent.provider"


def read_keychain_key(account: str) -> str:
    """Read only this app's non-syncing item, never another service's key."""
    if account not in {"openai", "gemini"}:
        raise SessionDenied("provider_key_unavailable")
    try:
        import Security as sec

        query = {
            sec.kSecClass: sec.kSecClassGenericPassword,
            sec.kSecAttrService: KEYCHAIN_SERVICE,
            sec.kSecAttrAccount: account,
            sec.kSecAttrSynchronizable: False,
            sec.kSecMatchLimit: sec.kSecMatchLimitOne,
            sec.kSecReturnData: True,
        }
        status, result = sec.SecItemCopyMatching(query, None)
        if status == sec.errSecSuccess and result is not None:
            return bytes(result).decode("ascii")
    except ImportError:
        raise SessionDenied("provider_keychain_bridge_missing") from None
    except Exception:
        raise SessionDenied("provider_key_unavailable") from None
    raise SessionDenied("provider_key_unavailable")


def choose_planner(provider: str, model: str | None):
    if provider == "fake":
        return FakePlanner()
    if provider == "openai":
        from .openai_provider import OpenAIPlanner
        return OpenAIPlanner(model=model, key=lambda: read_keychain_key("openai"), exact_text=TEXT)
    if provider == "gemini":
        from .gemini_provider import GeminiPlanner
        return GeminiPlanner(key=lambda: read_keychain_key("gemini"), exact_text=TEXT)
    raise SessionDenied("provider_not_supported")



def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True, help="Trusted locally built FixtureApp.app")
    parser.add_argument("--sha256", required=True, help="Pinned SHA-256 of this fixture's executable")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--window-id", type=int, help="Exact fixture window ID, not a desktop ID")
    mode.add_argument("--list-windows", action="store_true", help="List verified fixture window IDs without capturing")
    parser.add_argument("--provider", choices=("fake", "openai", "gemini"), default="fake",
                        help="Offline unless you explicitly choose a cloud provider")
    parser.add_argument("--model", help="Explicit vision-capable OpenAI model ID")
    args = parser.parse_args(argv)
    if (args.provider == "openai") != bool(args.model):
        parser.error("--model is required only with --provider openai")
    if args.list_windows and args.provider != "fake":
        parser.error("--list-windows does not use an API provider")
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
    is_cloud = args.provider != "fake"
    print('This checks one FixtureApp window and sets its Search field to "Demo". '
          "No microphone, physical mouse events, or other app access.")
    if is_cloud:
        print(f"Cloud opt-in: the synthetic FixtureApp image and fixed instruction go to {args.provider}. "
              "Never use private content. Provider terms and charges or quotas apply.")
    else:
        print("Offline scripted planner. No network access.")
    try:
        consent_phrase = "RUN CLOUD FIXTURE" if is_cloud else "RUN FIXTURE"
        if input(f"Type {consent_phrase} to proceed: ") != consent_phrase:
            return 2
        print("Focus the approved blank FixtureApp window within five seconds; Ctrl+C cancels.", flush=True)
        time.sleep(5)
        from .macos_fixture import MacFixturePort
        port = MacFixturePort(bundle=args.bundle, sha256=args.sha256, window_id=args.window_id, exact_text=TEXT)
        planner = choose_planner(args.provider, args.model)
        session = Session(Consent(port.window, args.provider, share_screen=is_cloud,
                                  allow_fixture_input=True, exact_text=TEXT), port, planner)
        actions = asyncio.run(session.run("Focus the fixture search field and type Demo."))
        print(json.dumps({"actions": actions, "backend": "macos-fixture", "provider": args.provider, "cloud_opt_in": is_cloud,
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
