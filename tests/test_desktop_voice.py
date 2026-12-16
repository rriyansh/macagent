import json
from pathlib import Path

import httpx
import pytest

from app import desktop_voice as voice


def test_kilo_route_is_explicit_free_nvidia_model(monkeypatch):
    monkeypatch.setenv("KILO_API_KEY", "fixture")
    route = voice.selected_route("kilo")
    assert route.model == "nvidia/nemotron-3.5-super-vl:free"
    assert route.endpoint == "https://ai-gateway.kilo.ai/api/v1/chat/completions"
    assert "fixture" not in repr(route)


def test_local_stays_on_loopback_and_nvidia_uses_its_own_key(monkeypatch):
    monkeypatch.setenv("KILO_API_KEY", "kilo-test")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvidia-test")
    assert voice.selected_route("local").endpoint.startswith("http://127.0.0.1:11434/")
    assert not voice.selected_route("local").key
    assert voice.selected_route("nvidia").key == "nvidia-test"


def test_vision_encodes_only_one_selected_frame(monkeypatch):
    monkeypatch.setenv("KILO_API_KEY", "test-key")
    def respond(request):
        data = json.loads(request.content)
        assert request.headers["authorization"] == "Bearer test-key"
        assert data["messages"][1]["content"] == [
            {"type": "text", "text": "What do you see?"},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,/9j/"}},
        ]
        assert "tools" not in data
        return httpx.Response(200, json={"choices": [{"message": {"content": "Sample \u001btext"}}]})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert voice.ask(client, voice.selected_route("kilo"), "What do you see?", b"\xff\xd8\xff") == "Sample text"


def test_declining_cloud_capture_never_makes_request(monkeypatch):
    captured = []
    def capture(directory):
        path = Path(directory) / "snapshot.jpg"
        path.write_bytes(b"\xff\xd8\xff")
        captured.append(path)
        return path.read_bytes()
    answers = iter(["What's shown?", "no"])
    monkeypatch.setattr(voice, "capture_screen", capture)
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setenv("NVIDIA_API_KEY", "fixture")
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("must not send"))) as client:
        assert voice.screen_turn(client, voice.selected_route("nvidia")) is None
    assert not captured[0].exists()


def test_no_retry_or_provider_switch_on_rate_limit(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "fixture")
    urls = []
    def limited(request):
        urls.append(str(request.url))
        return httpx.Response(429, json={"secret": "must not print"})
    with httpx.Client(transport=httpx.MockTransport(limited)) as client:
        with pytest.raises(voice.VoiceError, match="rate limit"):
            voice.ask(client, voice.selected_route("nvidia"), "sample")
    assert urls == ["https://integrate.api.nvidia.com/v1/chat/completions"]


def test_voice_input_stays_local_when_declined(monkeypatch):
    answers = iter(["/voice", "no", "/quit"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(voice, "record_voice", lambda: "Private transcript")
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("must not send"))) as client:
        voice.session(client, voice.selected_route("local"))


def test_recording_is_bounded_and_cleans_files(tmp_path, monkeypatch):
    model = tmp_path / "model.bin"
    model.touch()
    called = []
    monkeypatch.setenv("VOICE_WHISPER_MODEL", str(model))
    monkeypatch.setenv("VOICE_LANGUAGE", "hi")
    def native(args, *, timeout):
        called.append((args, timeout))
        if args[0] == "ffmpeg":
            Path(args[-1]).touch()
        else:
            Path(args[-1]).with_suffix(".txt").write_text("Sample transcript")
    monkeypatch.setattr(voice, "native", native)
    assert voice.record_voice() == "Sample transcript"
    assert called[0][0][called[0][0].index("-i") + 1] == "none:default"
    assert called[0][0][called[0][0].index("-t") + 1] == "8"
    assert called[1][0][called[1][0].index("-l") + 1] == "hi"
    assert not Path(called[0][0][-1]).exists()
