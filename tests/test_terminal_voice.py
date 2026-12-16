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

    def test_local_answer_only_with_explicit_flag_and_speech_opt_in(self):
        with (
            patch.object(voice.sys, "platform", "darwin"),
            patch.object(voice.sys, "stdin", SimpleNamespace(isatty=lambda: True)),
            patch.object(voice, "transcribe", return_value="What's next?"),
            patch.object(voice, "ask_local", return_value="Run your tests.") as ask,
            patch.object(voice, "speak_local") as speak,
        ):
            args = ["--listen", "--model", "fixture.bin"]
            self.assertEqual(voice.main(args), 0)
            ask.assert_not_called()
            speak.assert_not_called()
            self.assertEqual(voice.main(args + ["--ask-local", "--speak"]), 0)
            ask.assert_called_once_with("What's next?")
            speak.assert_called_once_with("Run your tests.")
            self.assertIn("Run your tests.\n", self.readouterr().out)

    def test_local_answer_uses_loopback_without_auth_and_sanitizes(self):
        with patch.object(voice.http.client, "HTTPConnection") as connect:
            conn = connect.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = voice.json.dumps({
                "message": {"content": "First line\nSecond\u001b line"}
            }).encode()
            self.assertEqual(voice.ask_local("test"), "First line Second line")
            connect.assert_called_once_with("127.0.0.1", 11434, timeout=45)
            method, path, payload, headers = conn.request.call_args.args
            self.assertEqual((method, path), ("POST", "/api/chat"))
            self.assertEqual(headers, {"Content-Type": "application/json"})
            self.assertFalse(voice.json.loads(payload)["stream"])
            conn.close.assert_called_once()

    def test_local_answer_rejects_redirect_missing_model_and_oversized_response(self):
        for status, response_body, message in [
            (302, b"", "HTTP 302"),
            (404, b"", "ollama pull"),
            (200, b"x" * 65537, "oversized"),
            (200, b"{bad", "invalid response"),
        ]:
            with self.subTest(status=status, message=message):
                with patch.object(voice.http.client, "HTTPConnection") as connect:
                    conn = connect.return_value
                    conn.getresponse.return_value.status = status
                    conn.getresponse.return_value.read.return_value = response_body
                    with self.assertRaisesRegex(voice.VoiceError, message):
                        voice.ask_local("test")
                    self.assertEqual(conn.request.call_count, 1)
                    conn.close.assert_called_once()

    def test_say_reads_untrusted_answer_as_data_not_arguments(self):
        with patch.object(voice.subprocess, "run") as run:
            voice.speak_local("--unknown-option; echo not-a-command")
        self.assertEqual(run.call_args.args[0], ["/usr/bin/say", "-f", "-"])
        self.assertEqual(run.call_args.kwargs["input"], "--unknown-option; echo not-a-command")
        self.assertEqual(run.call_args.kwargs["timeout"], 45)
