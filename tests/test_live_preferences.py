import json
import os
import stat

import pytest

from app.live_session.preferences import (
    ACTION_DELAY_SECONDS,
    PROVIDER_BUDGETS,
    ActionPace,
    LivePreferences,
    PreferencesError,
    PreferenceStore,
    ProviderSpeed,
)

private_fs = pytest.mark.skipif(
    not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "geteuid"),
    reason="private storage requires owned directory descriptors",
)


def test_profiles_do_not_change_one_another():
    defaults = LivePreferences()
    fast_actions = LivePreferences(action_pace=ActionPace.FAST)
    fast_provider = LivePreferences(provider_speed=ProviderSpeed.FASTEST)
    assert fast_actions.provider_speed == defaults.provider_speed
    assert fast_provider.action_pace == defaults.action_pace
    assert 0 < ACTION_DELAY_SECONDS[ActionPace.FAST] < ACTION_DELAY_SECONDS[ActionPace.BALANCED]
    assert ACTION_DELAY_SECONDS[ActionPace.BALANCED] < ACTION_DELAY_SECONDS[ActionPace.DELIBERATE]
    assert 0 < PROVIDER_BUDGETS[ProviderSpeed.FASTEST].timeout_seconds < PROVIDER_BUDGETS[ProviderSpeed.DEFAULT].timeout_seconds


def test_optional_instructions_are_sanitized_and_provider_specific():
    preferences = LivePreferences(custom_instructions="  Keep it\r\nbrief\u202e\x00. ")
    assert preferences.custom_instructions == "Keep it\nbrief."
    assert preferences.provider_context(configured_provider="openai", approved_provider=None) is None
    assert preferences.provider_context(configured_provider="openai", approved_provider="gemini") is None
    assert preferences.provider_context(configured_provider="openai", approved_provider="openai") == "Keep it\nbrief."
    assert LivePreferences().provider_context(configured_provider="openai", approved_provider="openai") is None
    with pytest.raises(PreferencesError, match="too_long"):
        LivePreferences(custom_instructions="x" * 1001)


@private_fs
def test_round_trip_and_clear_are_private(tmp_path):
    directory = tmp_path.resolve() / "private"
    store = PreferenceStore(directory)
    assert store.load() == LivePreferences()
    assert not directory.exists()
    original = LivePreferences(ActionPace.FAST, ProviderSpeed.DEFAULT, "Short replies")
    store.save(original)
    path = directory / "live-preferences.json"
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert store.load() == original
    store.clear_custom_instructions()
    assert store.load() == LivePreferences(action_pace=ActionPace.FAST)
    assert list(directory.iterdir()) == [path]


@private_fs
def test_save_failure_preserves_old_preferences(tmp_path, monkeypatch):
    directory = tmp_path.resolve() / "private"
    store = PreferenceStore(directory)
    store.save(LivePreferences(custom_instructions="old"))

    def fail(*_, **__):
        raise OSError

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(PreferencesError, match="write_failed"):
        store.save(LivePreferences(custom_instructions="new"))
    assert store.load().custom_instructions == "old"
    assert [entry.name for entry in directory.iterdir()] == ["live-preferences.json"]


@private_fs
@pytest.mark.parametrize("target", ["file", "directory", "parent", "dangling", "hardlink"])
def test_links_are_rejected_without_altering_target(tmp_path, target):
    root = tmp_path.resolve()
    real = root / "real"
    real.mkdir(mode=0o700)
    original = real / "unrelated"
    original.write_text("unchanged")
    original.chmod(0o600)
    directory = root / "private"
    if target == "directory":
        directory.symlink_to(real)
    elif target == "parent":
        directory.symlink_to(real)
        directory /= "missing"
    else:
        directory.mkdir(mode=0o700)
        dest = directory / "live-preferences.json"
        if target == "hardlink":
            os.link(original, dest)
        else:
            dest.symlink_to(original if target == "file" else real / "missing")
    store = PreferenceStore(directory)
    with pytest.raises(PreferencesError):
        store.load()
    with pytest.raises(PreferencesError):
        store.save(LivePreferences())
    assert original.read_text() == "unchanged"


@private_fs
def test_unsafe_permissions_and_bad_json_fail_closed(tmp_path):
    directory = tmp_path.resolve() / "private"
    store = PreferenceStore(directory)
    store.save(LivePreferences())
    file = directory / "live-preferences.json"
    file.chmod(0o644)
    with pytest.raises(PreferencesError, match="unsafe_preferences_file"):
        store.load()
    file.chmod(0o600)
    config = json.loads(file.read_text())
    config["version"] = True
    file.write_text(json.dumps(config))
    with pytest.raises(PreferencesError, match="invalid_preferences_file"):
        store.load()
    directory.chmod(0o755)
    with pytest.raises(PreferencesError, match="unsafe_preferences_directory"):
        store.save(LivePreferences())


def test_known_status_has_next_step_and_unknown_text_is_not_rendered():
    from app.live_session.preferences import session_hint

    assert "Screen Recording" in session_hint("frame_capture_blocked").next_step
    assert session_hint("unexpected provider response containing private text") is None


@private_fs
def test_capture_history_keeps_only_latest_100_numeric_samples(tmp_path):
    from app.live_session.live_capture import CaptureMetrics
    from app.live_session.preferences import CaptureMetricsStore

    directory = tmp_path.resolve() / "private"
    store = CaptureMetricsStore(directory)
    assert store.read_metrics() == ()
    assert not directory.exists()
    for index in range(103):
        store.record_metrics(CaptureMetrics(index, None, 1, 2, None, 3))

    samples = CaptureMetricsStore(directory).read_metrics()
    assert [sample.first_frame_ms for sample in samples] == list(range(3, 103))
    path = directory / "capture-metrics.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_bytes())[1][0] == [3, None, 1, 2, None, 3]
    assert list(directory.iterdir()) == [path]
    assert store.load() == LivePreferences()


@private_fs
def test_capture_history_rejects_non_numeric_and_unsafe_files(tmp_path):
    from app.live_session.live_capture import CaptureMetrics
    from app.live_session.preferences import CaptureMetricsStore

    directory = tmp_path.resolve() / "private"
    store = CaptureMetricsStore(directory)
    with pytest.raises(PreferencesError, match="invalid_capture_metrics"):
        store.record_metrics(CaptureMetrics(b"not media storage", None, 1, 2, None, 3))
    assert not directory.exists()

    source = tmp_path / "unrelated"
    source.write_text("untouched")
    directory.mkdir(mode=0o700)
    (directory / "capture-metrics.json").symlink_to(source)
    with pytest.raises(PreferencesError, match="capture_metrics_write_failed"):
        store.record_metrics(CaptureMetrics(2, None, 1, 2, None, 3))
    assert source.read_text() == "untouched"
