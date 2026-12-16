import traceback

import pytest

from app.config import load


@pytest.mark.parametrize(
    ("name", "value", "diagnostic"),
    [
        ("PORT", "not-for-logs", "PORT must be an integer."),
        ("AGENT_MAX_TURNS", "not-for-logs", "AGENT_MAX_TURNS must be an integer."),
        ("MAX_STEPS", "not-for-logs", "MAX_STEPS must be an integer."),
        ("OLLAMA_TEMPERATURE", "not-for-logs", "OLLAMA_TEMPERATURE must be a finite number."),
        ("OLLAMA_TEMPERATURE", "nan", "OLLAMA_TEMPERATURE must be a finite number."),
        ("OLLAMA_TEMPERATURE", "infinity", "OLLAMA_TEMPERATURE must be a finite number."),
    ],
)
def test_invalid_numeric_settings_name_the_setting_without_echoing_input(
    monkeypatch, tmp_path, name, value, diagnostic
):
    monkeypatch.setenv("WORKSPACE", str(tmp_path))
    for setting in ("PORT", "AGENT_MAX_TURNS", "MAX_STEPS", "OLLAMA_TEMPERATURE"):
        monkeypatch.delenv(setting, raising=False)
    monkeypatch.setenv(name, value)

    with pytest.raises(ValueError) as error:
        load()

    assert str(error.value) == diagnostic
    assert value not in "".join(traceback.format_exception(error.value))


def test_numeric_settings_keep_explicit_values_and_legacy_max_steps(monkeypatch, tmp_path):
    monkeypatch.setenv("WORKSPACE", str(tmp_path))
    monkeypatch.setenv("PORT", '"9100"')
    monkeypatch.setenv("OLLAMA_TEMPERATURE", "0.25")
    monkeypatch.delenv("AGENT_MAX_TURNS", raising=False)
    monkeypatch.setenv("MAX_STEPS", "10")

    old_config = load()
    assert old_config.port == 9100
    assert old_config.ollama_temperature == 0.25
    assert old_config.max_steps == 10

    monkeypatch.setenv("AGENT_MAX_TURNS", "99")
    assert load().max_steps == 15


def test_skydive_flags_are_exact_on_opt_in(monkeypatch, tmp_path):
    monkeypatch.setenv("WORKSPACE", str(tmp_path))
    for value, expected in [("on", True), ("off", False), ("true", False),
                            ("1", False), ("yes", False), ("ON", False)]:
        monkeypatch.setenv("SKYDIVE_VOICE", value)
        assert load().skydive_voice is expected, value
