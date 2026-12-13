import pytest

import app.native.tools as tools
from app.native.mock_backend import MockBackend


@pytest.fixture
def mock_native(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NATIVE_ENABLED", "true")
    monkeypatch.setenv("NATIVE_APPS_ALLOW", "com.apple.finder,com.apple.TextEdit")
    backend = MockBackend()
    monkeypatch.setattr(tools, "get_backend", lambda: backend)
    return backend
