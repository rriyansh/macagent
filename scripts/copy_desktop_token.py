"""Copy the configured desktop bearer token only when explicitly requested."""
import os
from pathlib import Path
import platform
import subprocess
import sys

from dotenv import load_dotenv


def main(env_file: Path | None = None) -> int:
    if platform.system() != "Darwin":
        print("Token copying is available on macOS only.", file=sys.stderr)
        return 1

    # Match app/config.py's dotenv precedence. Do not hand the dotenv contents
    # or any environment credentials to the clipboard subprocess.
    load_dotenv(env_file or Path(__file__).resolve().parents[1] / ".env", override=False)
    token = os.environ.get("APP_TOKEN", "").strip().strip('"')
    if not token or token == "change-me" or any(ord(c) < 32 or ord(c) == 127 for c in token):
        print("Set a valid desktop APP_TOKEN in .env before copying.", file=sys.stderr)
        return 1

    try:
        subprocess.run(
            ["/usr/bin/pbcopy"],
            input=token.encode(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={"LANG": "en_US.UTF-8"},
            check=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        print("Could not copy the desktop token. Run from your logged-in Mac session.", file=sys.stderr)
        return 1

    print("Desktop token copied. Paste it into Mac Agent's local login field.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
