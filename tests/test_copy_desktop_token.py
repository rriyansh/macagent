"""Clipboard tests use synthetic credentials and do not invoke pbcopy."""
import subprocess
from unittest.mock import patch

from scripts import copy_desktop_token as helper


def test_copies_only_synthetic_token_via_stdin(capsys):
    token = "fixture-token-0123"
    with patch.object(helper.platform, "system", return_value="Darwin"), patch.object(helper.sys.stdin, "isatty", return_value=True), \
         patch.object(helper, "_configured_token", return_value=token), \
         patch.object(helper.subprocess, "run") as copy:
        assert helper.main() == 0
    assert copy.call_args.args == (["/usr/bin/pbcopy"],)
    assert copy.call_args.kwargs == {
        "input": token.encode(), "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL, "env": {"LANG": "en_US.UTF-8"},
        "check": True, "timeout": 5,
    }
    captured = capsys.readouterr()
    assert "Desktop token copied" in captured.out
    assert token not in captured.out + captured.err


def test_non_mac_never_reads_credentials(capsys):
    with patch.object(helper.platform, "system", return_value="Linux"), \
         patch.object(helper, "_configured_token") as load, \
         patch.object(helper.subprocess, "run") as copy:
        assert helper.main() == 1
    load.assert_not_called()
    copy.assert_not_called()
    assert "macOS only" in capsys.readouterr().err


def test_rejects_placeholder_and_multiline_credentials(capsys):
    for token in ("", "change-me", "fixture-token\nnext-line", "fixture\x7ftoken"):
        with patch.object(helper.platform, "system", return_value="Darwin"), patch.object(helper.sys.stdin, "isatty", return_value=True), \
             patch.object(helper, "_configured_token", return_value=token), \
             patch.object(helper.subprocess, "run") as copy:
            assert helper.main() == 1
            copy.assert_not_called()
    assert "fixture" not in capsys.readouterr().err


def test_subprocess_error_does_not_echo_credentials(capsys):
    token = "fixture-token-0123"
    error = subprocess.CalledProcessError(1, ["/usr/bin/pbcopy"], output=token.encode())
    with patch.object(helper.platform, "system", return_value="Darwin"), patch.object(helper.sys.stdin, "isatty", return_value=True), \
         patch.object(helper, "_configured_token", return_value=token), \
         patch.object(helper.subprocess, "run", side_effect=error):
        assert helper.main() == 1
    captured = capsys.readouterr()
    assert token not in captured.out + captured.err
    assert "Could not copy" in captured.err


def test_prefers_environment_without_reading_local_file():
    with patch.dict(helper.os.environ, {"APP_TOKEN": "fixture-environment-token"}, clear=True), \
         patch("dotenv.dotenv_values") as check_file:
        assert helper._configured_token() == "fixture-environment-token"
    check_file.assert_not_called()


def test_falls_back_to_mocked_local_file():
    with patch.dict(helper.os.environ, {}, clear=True), \
         patch("dotenv.dotenv_values", return_value={"APP_TOKEN": "fixture-file-token"}) as check_file:
        assert helper._configured_token() == "fixture-file-token"
    check_file.assert_called_once()


def test_noninteractive_mac_never_reads_credentials():
    with patch.object(helper.platform, "system", return_value="Darwin"), \
         patch.object(helper.sys.stdin, "isatty", return_value=False), \
         patch.object(helper, "_configured_token") as load, \
         patch.object(helper.subprocess, "run") as copy:
        assert helper.main() == 1
    load.assert_not_called()
    copy.assert_not_called()
