"""One-shot, local-only terminal dictation on macOS."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unicodedata


class VoiceError(Exception):
    """Actionable error that does not include captured data."""


def executable(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise VoiceError(f"Missing {name}. See the terminal dictation setup in README.md.")
    return str(Path(path).resolve())


def run_local(args: list[str], *, seconds: int) -> None:
    # Use resolved executables, no shell or inherited API keys/proxy configuration.
    try:
        subprocess.run(
            args, timeout=seconds, check=True,
            env={"PATH": os.defpath, "LC_ALL": "C"},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        raise VoiceError(f"{Path(args[0]).name} timed out.") from None
    except (OSError, subprocess.CalledProcessError):
        raise VoiceError(
            f"{Path(args[0]).name} failed. Check microphone permission, device, and model."
        ) from None


def transcribe(model: Path, seconds: int, language: str) -> str:
    if not model.is_file():
        raise VoiceError("Choose a downloaded local whisper.cpp model using --model.")
    ffmpeg, whisper = executable("ffmpeg"), executable("whisper-cli")
    with TemporaryDirectory(prefix="macagent-voice-") as scratch:
        wav = Path(scratch) / "utterance.wav"
        output = Path(scratch) / "utterance"
        print(f"Recording for {seconds}s. Speak now; Ctrl+C cancels.", file=sys.stderr, flush=True)
        run_local(
            [ffmpeg, "-nostdin", "-f", "avfoundation", "-i", "none:default",
             "-t", str(seconds), "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(wav)],
            seconds=seconds + 10,
        )
        print("Recording stopped. Transcribing locally…", file=sys.stderr, flush=True)
        run_local(
            [whisper, "-m", str(model), "-f", str(wav), "-l", language,
             "-ng", "-otxt", "-of", str(output)],
            seconds=120,
        )
        try:
            with output.with_suffix(".txt").open(encoding="utf-8") as stream:
                raw = stream.read(2000)
        except (OSError, UnicodeError):
            raise VoiceError("No readable transcript was produced.") from None
        # Do not let transcript text inject escape sequences into terminal output.
        return "".join(c for c in raw if c == " " or not unicodedata.category(c).startswith("C")).strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen", action="store_true", help="explicitly record one utterance")
    parser.add_argument("--model", type=Path, help="path to an existing local whisper.cpp model")
    parser.add_argument("--seconds", type=int, choices=range(2, 16), default=8, metavar="2–15")
    parser.add_argument("--language", choices=("auto", "en", "hi", "fr", "es"), default="auto")
    args = parser.parse_args(argv)
    if not args.listen or args.model is None:
        parser.error("--listen and --model are required to record")
    if sys.platform != "darwin" or not sys.stdin.isatty():
        print("Run this command interactively in Terminal on your Mac.", file=sys.stderr)
        return 1
    try:
        transcript = transcribe(args.model.expanduser().resolve(), args.seconds, args.language)
    except KeyboardInterrupt:
        print("Cancelled; no transcript retained.", file=sys.stderr)
        return 130
    except VoiceError as error:
        print(str(error), file=sys.stderr)
        return 1
    if not transcript:
        print("No speech detected.", file=sys.stderr)
        return 1
    print(transcript)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
