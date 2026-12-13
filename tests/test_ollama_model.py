import io
import json

import pytest

from scripts import ollama_model


@pytest.mark.parametrize(("ram", "expected"), [
    (4, "qwen3:1.7b"), (8, "qwen3:4b"), (15.9, "qwen3:4b"),
    (16, "qwen3:8b"), (24, "qwen3:8b"), (32, "qwen3:14b"),
])
def test_conservative_sizing(ram, expected):
    assert ollama_model.choose_model(ram) == expected


@pytest.mark.parametrize("ram", [0, -1, float("nan"), float("inf")])
def test_bad_ram_is_rejected(ram):
    with pytest.raises(ValueError, match="positive finite"):
        ollama_model.choose_model(ram)


@pytest.mark.parametrize(("data", "expected"), [
    ({"capabilities": ["completion", "tools"]}, True),
    ({"capabilities": ["completion"]}, False),
])
def test_capability_probe_is_local_and_metadata_only(monkeypatch, data, expected):
    class Opener:
        def open(self, request, timeout):
            assert request.full_url == "http://127.0.0.1:11434/api/show"
            assert request.method == "POST"
            assert timeout == 4
            assert json.loads(request.data) == {"model": "qwen3:4b"}
            return io.BytesIO(json.dumps(data).encode())

    monkeypatch.setattr(ollama_model, "build_opener", lambda *handlers: Opener())
    assert ollama_model.check_tools("qwen3:4b") is expected


def test_no_external_or_arbitrary_model_reference():
    with pytest.raises(ValueError, match="supported"):
        ollama_model.check_tools("example.com/qwen:latest")
