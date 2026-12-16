"""Local terminal entry point for the pinned upstream macOS client."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from .native_client_policy import NativePolicy, READ_ONLY, clean
from .skydive_adapter import PIN, SkydiveAdapter, SkydiveError


def metadata_env(home: str) -> dict[str, str]:
    values = {"PATH": "/usr/bin:/bin", "HOME": home}
    if os.getenv("TMPDIR"):
        values["TMPDIR"] = os.environ["TMPDIR"]
    return values


def verify_inputs(adapter, client, digest):
    if adapter.engine != "live":
        raise SkydiveError("skydive_live_flag_required")
    if sys.platform != "darwin":
        raise SkydiveError("skydive_requires_macos")
    if not adapter.python.is_file():
        raise SkydiveError("skydive_requires_upstream")
    env = metadata_env(str(Path.home()))
    env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", GIT_OPTIONAL_LOCKS="0")

    def git(*args):
        return subprocess.check_output(
            ["/usr/bin/git", "-C", str(adapter.upstream), *args],
            text=True, env=env, stderr=subprocess.DEVNULL, timeout=8,
        ).strip()

    try:
        if (git("rev-parse", "HEAD") != PIN or git("status", "--porcelain", "--untracked-files=all")
                or not (adapter.upstream / "src/openskydive/__init__.py").is_file()):
            raise SkydiveError("skydive_requires_upstream")
    except (OSError, subprocess.SubprocessError) as exc:
        raise SkydiveError("skydive_requires_upstream") from exc

    try:
        with client.open("rb") as binary:
            if hashlib.file_digest(binary, "sha256").hexdigest() != digest:
                raise SkydiveError("skydive_native_client_digest_mismatch")
        subprocess.run(
            ["/usr/bin/codesign", "--verify", "--strict", str(client)],
            check=True, env=env, capture_output=True, timeout=8,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SkydiveError("skydive_native_client_unverified") from exc
    return env


def required_permissions(report: str, mode: str) -> bool:
    needed = {"Screen Recording", "Accessibility"}
    if mode in {"drive", "background"}:
        needed.update(("Post events", "Listen to input"))
    granted = {line.split("  (", 1)[0].removeprefix("ok  ").strip()
               for line in report.splitlines() if line.startswith("ok  ")}
    return needed <= granted


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=("guide", "background", "drive"))
    parser.add_argument("--target", required=True, help="One running app's bundle identifier")
    parser.add_argument("--client", required=True, type=Path, help="Locally built, signed pinned client")
    parser.add_argument("--client-sha256", required=True, help="SHA-256 of your local client binary")
    parser.add_argument("--task", required=True, help="Non-sensitive task description")
    parser.add_argument("--allow-button", help="Exact label of one permitted button")
    parser.add_argument("--allow-field", help="Exact label of one permitted text field")
    parser.add_argument("--allow-text", help="Exact non-sensitive replacement text")
    parser.add_argument("--apply", action="store_true", help="Arm a single scoped action; still requires overlay approval")
    parser.add_argument("--once", type=int, default=150, choices=range(10, 241), metavar="10..240")
    args = parser.parse_args()
    try:
        if not clean(args.task, 500):
            raise SkydiveError("skydive_native_invalid_task")
        if args.mode != "guide" and not args.apply:
            raise SkydiveError("skydive_native_action_requires_apply")
        if args.apply and READ_ONLY.search(args.task):
            raise SkydiveError("skydive_native_read_only_conflict_use_guide")
        if args.apply and (not sys.stdin.isatty() or not sys.stdout.isatty()):
            raise SkydiveError("skydive_live_not_confirmed")
        policy = NativePolicy(args.mode, args.target, args.apply, args.allow_button, args.allow_field, args.allow_text)
        adapter = SkydiveAdapter()
        client = args.client.expanduser().resolve()
        env = verify_inputs(adapter, client, args.client_sha256)
        report = subprocess.check_output([str(client), "doctor"], env=env, text=True,
                                         stderr=subprocess.DEVNULL, timeout=8)
        if not required_permissions(report, args.mode):
            raise SkydiveError("skydive_requires_permissions")
        # The task and permitted text are sent to the worker over stdin, not as
        # worker arguments or through environment variables.
        spec = json.dumps({"policy": vars(policy), "task": args.task, "seconds": args.once})
        return subprocess.run(
            [str(adapter.python), "-I", str(Path(__file__).with_name("native_client_worker.py")),
             str(adapter.upstream / "src"), str(client)],
            input=spec, text=True, env=env, check=False,
        ).returncode
    except (ValueError, SkydiveError) as exc:
        code = str(exc)
        print(json.dumps({"error": code if code.startswith("skydive_") else "skydive_native_configuration"}), file=sys.stderr)
    except (OSError, subprocess.SubprocessError):
        print('{"error":"skydive_native_client_failed"}', file=sys.stderr)
    except KeyboardInterrupt:
        return 130
    return 2


if __name__ == "__main__":
    sys.exit(main())
