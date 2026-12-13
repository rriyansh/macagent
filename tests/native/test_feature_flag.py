import pytest

from app import native, phone
from app.native import share, stream
from app.native.mock_backend import MockBackend
from tests.test_phone import AUTH, client_for


def test_disabled_route_returns_structured_503(monkeypatch, tmp_path):
    client, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setenv("NATIVE_ENABLED", "false")
    result = client.get("/api/native/stream?app=Finder", headers=AUTH)
    assert result.status_code == 503 and result.json()["detail"]["error"] == "native_disabled"


def test_runtime_never_falls_back_to_mock(monkeypatch):
    monkeypatch.setenv("NATIVE_ENABLED", "true")
    monkeypatch.setenv("NATIVE_BACKEND", "mock")
    with pytest.raises(native.NativeError, match="native_macos_required"):
        native.get_backend()


def test_stream_requires_pairing_identity_and_local_window(monkeypatch, tmp_path):
    client, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setenv("NATIVE_ENABLED", "true")
    assert client.get("/api/native/stream?app=Finder").status_code == 401
    assert client.get("/api/native/stream?app=Finder", headers=AUTH).status_code == 403
    monkeypatch.setenv("NATIVE_APPS_ALLOW", "com.apple.finder")
    monkeypatch.setenv("PHONE_APPS", "com.apple.finder")
    monkeypatch.setattr(phone, "_native_tailscale", lambda request: True)
    backend = MockBackend()
    monkeypatch.setattr(native, "get_backend", lambda: backend)
    url = "/api/native/stream?app=Finder"
    assert client.get(url, headers=AUTH).status_code == 409
    share.create(backend.windows("com.apple.finder")[0])
    capture = stream.frames
    monkeypatch.setattr(stream, "frames", lambda *args: capture(*args, duration=.36, interval=.05))
    result = client.get(url, headers=AUTH)
    assert result.status_code == 200 and result.text.count("event: frame") >= 2
    assert '"backend":"mock"' in result.text
    share.revoke()
    assert client.get(url, headers=AUTH).status_code == 409


def test_tailscale_gate_checks_exact_https_origin_and_login(monkeypatch):
    from starlette.requests import Request
    monkeypatch.setenv("NATIVE_TAILSCALE_ORIGIN", "https://mac.tail.ts.net:8443")
    monkeypatch.setenv("NATIVE_TAILSCALE_USER", "fixture@example.invalid")
    def request(extra=(), scheme="https"):
        return Request({"type":"http", "scheme":scheme, "path":"/",
                        "headers":[(b"host", b"mac.tail.ts.net:8443"), *extra]})
    identity = (b"tailscale-user-login", b"fixture@example.invalid")
    assert phone._native_tailscale(request([identity]))
    assert not phone._native_tailscale(request())
    assert not phone._native_tailscale(request([identity], scheme="http"))
    assert not phone._native_tailscale(request([identity, (b"origin", b"https://other.invalid")]))


def test_local_window_lease_rejected_when_symlinked(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    lease = share._folder() / share.NAME
    other = tmp_path / "outside"
    other.write_text("{}")
    lease.symlink_to(other)
    with pytest.raises(native.NativeError, match="native_window_not_approved"):
        share.read("com.apple.finder")


def test_renewal_during_capture_drops_frame_from_previous_approval(monkeypatch, tmp_path):
    client, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setenv("NATIVE_ENABLED", "true")
    monkeypatch.setenv("NATIVE_APPS_ALLOW", "com.apple.finder")
    monkeypatch.setenv("PHONE_APPS", "com.apple.finder")
    monkeypatch.setattr(phone, "_native_tailscale", lambda request: True)
    backend = MockBackend()
    original = backend.capture_window

    def renew(window):
        share.create(window)
        return original(window)

    monkeypatch.setattr(backend, "capture_window", renew)
    monkeypatch.setattr(native, "get_backend", lambda: backend)
    share.create(backend.windows("com.apple.finder")[0])
    result = client.get("/api/native/stream?app=Finder", headers=AUTH)
    assert result.status_code == 200
    assert "event: paused" in result.text
    assert "event: frame" not in result.text
