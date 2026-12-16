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
