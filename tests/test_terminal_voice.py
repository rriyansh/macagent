import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from tempfile import TemporaryDirectory
import unittest

from app import terminal_voice as voice


def check_explicit_listen(capsys):
    with patch.object(voice, "transcribe") as transcribe:
        with capsys.assertRaises(SystemExit) as caught:
            voice.main(["--model", "missing.bin"])
    assert caught.exception.code == 2
    assert "--listen and --model are required" in capsys.readouterr().err
    transcribe.assert_not_called()


def check_private_pipeline(tmp_path, capsys):
    model = tmp_path / "speech.bin"
    model.touch()
    scratch = None
    calls = []

    def fake_subprocess(args, **kwargs):
        nonlocal scratch
        calls.append((args, kwargs))
        if args[0].endswith("ffmpeg"):
            wav = Path(args[-1])
            scratch = wav.parent
            assert scratch.stat().st_mode & 0o777 == 0o700
            wav.write_bytes(b"offline fixture")
        else:
            output = Path(args[-1]).with_suffix(".txt")
            assert output.parent == scratch
            output.write_text("hello\x1b[31m world", encoding="utf-8")

    with (
        patch.object(voice.sys, "platform", "darwin"),
        patch.object(voice.sys, "stdin", SimpleNamespace(isatty=lambda: True)),
        patch.object(voice.shutil, "which", side_effect=lambda name: "/tools/" + name),
        patch.object(voice.subprocess, "run", side_effect=fake_subprocess),
        patch.dict(os.environ, {"OPENAI_API_KEY": "fixture-only-secret"}),
    ):
        assert voice.main(["--listen", "--model", str(model), "--seconds", "4"]) == 0

    assert scratch is not None and not scratch.exists()
    assert len(calls) == 2
    assert calls[0][0][:7] == [
        "/tools/ffmpeg", "-nostdin", "-f", "avfoundation", "-i", "none:default", "-t",
    ]
    assert calls[0][0][7] == "4"
    assert [args["timeout"] for _, args in calls] == [14, 120]
    assert "-m" in calls[1][0] and str(model) in calls[1][0]
    assert all(options["env"] == {"PATH": os.defpath, "LC_ALL": "C"} for _, options in calls)
    assert all(options["stdin"] == voice.subprocess.DEVNULL for _, options in calls)
    result = capsys.readouterr()
    assert result.out == "hello[31m world\n"
    assert "Recording stopped" in result.err


def check_interactive_guard(tmp_path):
    with patch.object(voice.sys, "platform", "linux"), patch.object(voice, "transcribe") as transcribe:
        assert voice.main(["--listen", "--model", str(tmp_path / "speech.bin")]) == 1
    transcribe.assert_not_called()


def check_cancel(tmp_path, capsys):
    with (
        patch.object(voice.sys, "platform", "darwin"),
        patch.object(voice.sys, "stdin", SimpleNamespace(isatty=lambda: True)),
        patch.object(voice, "transcribe", side_effect=KeyboardInterrupt),
    ):
        assert voice.main(["--listen", "--model", str(tmp_path / "speech.bin")]) == 130
    assert capsys.readouterr().out == ""

class TerminalVoiceTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.stdout = self.enterContext(redirect_stdout(StringIO()))
        self.stderr = self.enterContext(redirect_stderr(StringIO()))

    def readouterr(self):
        return SimpleNamespace(out=self.stdout.getvalue(), err=self.stderr.getvalue())

    def test_explicit_listen(self):
        check_explicit_listen(self)

    def test_private_pipeline(self):
        check_private_pipeline(Path(self.directory), self)

    def test_interactive_guard(self):
        check_interactive_guard(Path(self.directory))

    def test_cancel(self):
        check_cancel(Path(self.directory), self)
