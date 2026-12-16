from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def invoke_without_setup(tmp_path, *args):
    launcher = tmp_path / "run.sh"
    shutil.copyfile(ROOT / "run.sh", launcher)
    return subprocess.run(
        ["bash", str(launcher), *args],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=5,
    )


def test_launcher_help_does_not_need_setup(tmp_path):
    result = invoke_without_setup(tmp_path, "--help")
    assert result.returncode == 0
    assert "Usage: ./run.sh" in result.stdout
    assert "phone" in result.stdout
    assert result.stderr == ""


def test_unknown_launcher_command_fails_before_setup(tmp_path):
    result = invoke_without_setup(tmp_path, "not-a-command")
    assert result.returncode == 2
    assert "Unknown launcher command." in result.stderr
    assert "Missing .env" not in result.stderr


def test_extra_launcher_arguments_are_not_ignored(tmp_path):
    result = invoke_without_setup(tmp_path, "phone", "extra")
    assert result.returncode == 2
    assert "Usage: ./run.sh" in result.stderr


def test_copy_token_dispatches_before_port_and_ollama_checks(tmp_path):
    (tmp_path / ".env").touch()
    venv_bin = tmp_path / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    python = venv_bin / "python"
    python.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    python.chmod(0o755)
    result = invoke_without_setup(tmp_path, "copy-token")
    assert result.returncode == 0
    assert result.stdout == "scripts/copy_desktop_token.py\n"
    assert result.stderr == ""


def test_default_launcher_starts_only_the_voice_module(tmp_path):
    (tmp_path / ".env").touch()
    venv_bin = tmp_path / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    python = venv_bin / "python"
    python.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    python.chmod(0o755)
    result = invoke_without_setup(tmp_path)
    assert result.returncode == 0
    assert result.stdout.splitlines() == ["-m", "app.desktop_voice"]
    assert result.stderr == ""
