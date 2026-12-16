"""Copy the desktop bearer token to the local macOS clipboard on request."""
import os
from pathlib import Path
import platform
import subprocess
import sys


def _configured_token() -> str:
    # As in the desktop config, the process value wins over the local file.
    # Parse only if needed, and do not load other file credentials into the environment.
    from dotenv import dotenv_values

    value = os.environ.get("APP_TOKEN")
    if value is None:
        value = dotenv_values(Path(__file__).resolve().parents[1] / ".env").get("APP_TOKEN")
    return (value or "").strip().strip('"')


def main() -> int:
    if platform.system() != "Darwin":
        print("Token copying is available on macOS only.", file=sys.stderr)
        return 1

    if not sys.stdin.isatty():
        print("Run token copying directly from an interactive Mac terminal.", file=sys.stderr)
        return 1

    try:
        token = _configured_token()
    except (OSError, ValueError, ImportError):
        print("Could not read the desktop token. Check the local setup.", file=sys.stderr)
        return 1

    if not token or token == "change-me" or not token.isascii() or not token.isprintable():
        print("Set a valid desktop APP_TOKEN before copying.", file=sys.stderr)
        return 1

    try:
        subprocess.run(
            ["/usr/bin/pbcopy"],
            input=token.encode("ascii"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={"LANG": "en_US.UTF-8"},
            check=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        print("Could not copy the desktop token. Use your logged-in Mac session.", file=sys.stderr)
        return 1

    print("Desktop token copied. Paste it into the local Mac Agent login.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
