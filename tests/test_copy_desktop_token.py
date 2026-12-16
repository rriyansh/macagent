import subprocess

import pytest

from scripts import copy_desktop_token as copy


@pytest.fixture(autouse=True)
def isolate_environment(monkeypatch):
    for key in ("APP_TOKEN", "PHONE_TOKEN"):
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key)
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    monkeypatch.setattr(copy.platform, "system", lambda: "Darwin")


def test_copies_only_desktop_token_over_stdin_without_output(tmp_path, monkeypatch, capsys):
    env = tmp_path / ".env"
    env.write_text('APP_TOKEN="desktop-fixture"\nPHONE_TOKEN=phone-fixture\n')
    calls = []
    monkeypatch.setattr(copy.subprocess, "run", lambda args, **kw: calls.append((args, kw)))
    assert copy.main(env) == 0
    [(args, options)] = calls
    assert args == ["/usr/bin/pbcopy"]
    assert options["input"] == b"desktop-fixture"
    assert options["env"] == {"LANG": "en_US.UTF-8"}
    result = capsys.readouterr()
    assert "copied" in result.out
    assert "fixture" not in result.out + result.err


def test_environment_value_wins_and_clipboard_failure_does_not_echo(tmp_path, monkeypatch, capsys):
    env = tmp_path / ".env"
    env.write_text("APP_TOKEN=file-fixture\n")
    monkeypatch.setenv("APP_TOKEN", "override-fixture")

    def reject(args, **options):
        assert options["input"] == b"override-fixture"
        raise subprocess.CalledProcessError(1, args, output=b"override-fixture")

    monkeypatch.setattr(copy.subprocess, "run", reject)
    assert copy.main(env) == 1
    result = capsys.readouterr()
    assert "Could not copy" in result.err
    assert "fixture" not in result.out + result.err


@pytest.mark.parametrize("token", ["", "change-me", "two\nlines"])
def test_invalid_token_never_overwrites_clipboard(tmp_path, monkeypatch, token):
    monkeypatch.setenv("APP_TOKEN", token)
    monkeypatch.setattr(copy.subprocess, "run", lambda *a, **k: pytest.fail("clipboard must not change"))
    assert copy.main(tmp_path / ".env") == 1


def test_unsupported_platform_never_overwrites_clipboard(tmp_path, monkeypatch):
    monkeypatch.setattr(copy.platform, "system", lambda: "Linux")
    monkeypatch.setattr(copy.subprocess, "run", lambda *a, **k: pytest.fail("clipboard must not change"))
    assert copy.main(tmp_path / ".env") == 1
