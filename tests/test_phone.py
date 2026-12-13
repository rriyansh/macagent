import asyncio
import json
import os

import httpx


from app import phone
from app.main import app as desktop_app

class AsgiAccess:
    def __init__(self, app):
        self.app = app

    def request(self, method, path, **options):
        async def run():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app), base_url="http://testserver"
            ) as client:
                return await client.request(method, path, **options)
        return asyncio.run(run())

    def get(self, path, **options):
        return self.request("GET", path, **options)

    def post(self, path, **options):
        return self.request("POST", path, **options)


AUTH = {"Authorization": "Bearer " + "a" * 64}


def client_for(monkeypatch, tmp_path):
    root = tmp_path / "PhoneWorkspace"
    root.mkdir()
    monkeypatch.setattr(phone.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("PHONE_TOKEN", "a" * 64)
    monkeypatch.setenv("PHONE_WORKSPACE", str(root))
    monkeypatch.setenv("PHONE_APPS", "com.apple.Notes,-unexpected")
    return AsgiAccess(phone.app), root


def test_pairing_and_safe_native_actions(monkeypatch, tmp_path):
    api, root = client_for(monkeypatch, tmp_path)
    assert api.get("/api/phone/apps").status_code == 401
    assert api.get("/api/phone/apps", headers=AUTH).json() == {"apps": ["com.apple.Notes"]}
    assert api.post("/api/phone/open", headers=AUTH, json={"bundle": "com.apple.Terminal"}).status_code == 403
    assert api.post("/api/chat", headers=AUTH, json={}).status_code == 404
    assert api.post("/api/command", headers=AUTH, json={}).status_code == 404
    assert api.post("/api/upload", headers=AUTH).status_code == 404
    assert api.get("/").headers["Cache-Control"] == "no-store"
    assert api.get("/phone-static/phone.js").is_success


def test_review_enforced_and_changes_guarded(monkeypatch, tmp_path):
    api, root = client_for(monkeypatch, tmp_path)
    file = root / "draft.md"
    file.write_text("one")
    get = api.get("/api/phone/file", params={"name": file.name}, headers=AUTH).json()
    assert get["content"] == "one"
    payload = {"name": file.name, "content": "two", "revision": get["revision"], "approved": False}
    assert api.post("/api/phone/file", json=payload, headers=AUTH).status_code == 403
    assert file.read_text() == "one"
    payload["approved"] = True
    file.write_text("three")
    assert api.post("/api/phone/file", json=payload, headers=AUTH).status_code == 409
    assert file.read_text() == "three"
    payload["revision"] = api.get("/api/phone/file", params={"name": file.name}, headers=AUTH).json()["revision"]
    assert api.post("/api/phone/file", json=payload, headers=AUTH).is_success
    assert file.read_text() == "two"


def test_paths_and_nonregular_items_refused(monkeypatch, tmp_path):
    api, root = client_for(monkeypatch, tmp_path)
    private = tmp_path / "private.md"
    private.write_text("sensitive")
    (root / "linked.md").symlink_to(private)
    os.link(private, root / "hard.md")
    for name in ("../private.md", ".hidden.md", "x.py", "linked.md", "hard.md"):
        response = api.get("/api/phone/file", params={"name": name}, headers=AUTH)
        assert response.status_code in (400, 403, 404)
        assert "sensitive" not in response.text
    assert private.read_text() == "sensitive"


def test_desktop_routes_refuse_a_remote_host():
    client = AsgiAccess(desktop_app)
    assert client.get("/api/health").status_code == 403


def test_chat_stream_json_and_backend_fencing(monkeypatch):
    original = httpx.AsyncClient
    destinations = []

    async def fixture(request):
        destinations.append(str(request.url))
        data = json.loads(request.content)
        assert data["stream"] is True and "tools" not in data
        assert data["messages"][-1]["content"] == "hello"
        if request.url.host == "127.0.0.1":
            assert "authorization" not in request.headers
            assert data["think"] is False
            return httpx.Response(200, content=b'{"message":{"content":"local"}}\n')
        assert request.headers["authorization"] == "Bearer dummy-nvidia"
        return httpx.Response(200, content=b'data: {"choices":[{"delta":{"content":"cloud"}}]}\n\ndata: [DONE]\n\n')

    def transport(**kwargs):
        return original(transport=httpx.MockTransport(fixture), **kwargs)

    monkeypatch.setattr(phone.httpx, "AsyncClient", transport)

    async def collect():
        return [part async for part in phone._text_stream(phone.PhoneChat(message="hello"))]

    assert asyncio.run(collect()) == ["local"]
    monkeypatch.setenv("PHONE_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_MODEL", "dummy-model")
    monkeypatch.setenv("NVIDIA_API_KEY", "dummy-nvidia")
    assert asyncio.run(collect()) == ["cloud"]
    assert destinations == ["http://127.0.0.1:11434/api/chat", "https://integrate.api.nvidia.com/v1/chat/completions"]


def test_model_catalog_and_exact_selection_are_authenticated(monkeypatch, tmp_path):
    api, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setenv("PHONE_PROVIDER", "ollama")
    original = httpx.AsyncClient
    calls = []

    async def fixture(request):
        calls.append((request.method, str(request.url)))
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [
                {"name": "zeta:latest"},
                {"model": "alpha:4b"},
                {"name": phone.settings.ollama_fast_model},
                {"name": "zeta:latest"},
                {"name": "not a tag"},
                {"name": "qwen:cloud"},
                {"name": "qwen:big-cloud"},
                {"name": "alias:latest", "remote_host": "https://ollama.com"},
                {"name": "x" * (phone.MAX_MODEL_TAG + 1)},
                None,
            ]})
        assert request.url.path == "/api/chat"
        body = json.loads(request.content)
        assert body["model"] == "zeta:latest"
        assert body["think"] is False and "tools" not in body
        assert "Authorization" not in request.headers
        return httpx.Response(200, content=(
            b'{"message":{"thinking":"private","content":"<thi"}}\n'
            b'{"message":{"content":"nk>hidden</thi"}}\n'
            b'{"message":{"content":"nk>hello"}}\n'
            b'{"message":{"content":" world"}}\n'
        ))

    def factory(**options):
        if "transport" in options:
            return original(**options)
        assert options["trust_env"] is False
        return original(transport=httpx.MockTransport(fixture), **options)

    monkeypatch.setattr(phone.httpx, "AsyncClient", factory)
    assert api.get("/api/phone/models").status_code == 401
    assert api.post("/api/phone/chat", json={"message": "Hi", "model": "zeta:latest"}).status_code == 401
    assert calls == []
    models = api.get("/api/phone/models", headers=AUTH).json()
    assert models == {
        "models": sorted(["alpha:4b", phone.settings.ollama_fast_model, "zeta:latest"]),
        "default": phone.settings.ollama_fast_model,
    }
    assert api.post("/api/phone/chat", json={"message": "Hi", "model": "ZETA:latest"}, headers=AUTH).status_code == 422
    assert api.post("/api/phone/chat", json={"message": "Hi", "tools": []}, headers=AUTH).status_code == 422
    assert all(method == "GET" for method, _ in calls)
    stream = api.post("/api/phone/chat", json={"message": "Hi", "model": "zeta:latest"}, headers=AUTH)
    assert stream.is_success
    frames = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")]
    assert frames == [
        {"type": "status", "stage": "generating"},
        {"type": "text", "text": "hello"},
        {"type": "text", "text": " world"},
        {"type": "done"},
    ]
    assert calls[-1] == ("POST", "http://127.0.0.1:11434/api/chat")
    monkeypatch.setenv("PHONE_PROVIDER", "nvidia")
    before = calls[:]
    assert api.get("/api/phone/models", headers=AUTH).json() == {"models": [], "default": None}
    assert api.post("/api/phone/chat", json={"message": "Hi", "model": "zeta:latest"}, headers=AUTH).status_code == 400
    assert calls == before


def test_model_catalog_failure_is_bounded(monkeypatch, tmp_path):
    api, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setenv("PHONE_PROVIDER", "ollama")
    original = httpx.AsyncClient
    responses = iter([
        httpx.Response(200, content=b"x" * (phone.MAX_MODEL_CATALOG + 1)),
        httpx.Response(200, json={"models": None}),
        httpx.Response(302, headers={"Location": "https://example.invalid/"}),
        httpx.Response(200, json={"models": []}),
    ])

    def fixture(request):
        assert str(request.url) == "http://127.0.0.1:11434/api/tags"
        return next(responses)

    def factory(**options):
        if "transport" in options:
            return original(**options)
        return original(transport=httpx.MockTransport(fixture), **options)

    monkeypatch.setattr(phone.httpx, "AsyncClient", factory)
    for _ in range(3):
        result = api.get("/api/phone/models", headers=AUTH)
        assert result.status_code == 503
        assert "Ollama" in result.json()["detail"]
    assert api.get("/api/phone/models", headers=AUTH).json() == {"models": [], "default": None}


def test_provider_frames_keep_split_utf8_and_cap_unterminated_lines():
    class ProviderStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'{"text":"caf\xc3'
            yield b'\xa9"}\r\n'
            yield b"y" * (phone.MAX_PROVIDER_FRAME + 1)

    async def check():
        response = httpx.Response(200, stream=ProviderStream())
        frames = phone._provider_frames(response)
        assert await anext(frames) == '{"text":"café"}'
        try:
            await anext(frames)
        except ValueError as error:
            assert "too large" in str(error)
        else:
            raise AssertionError("An oversized frame was accepted")

    asyncio.run(check())


def test_discovered_launch_opt_in_is_path_bound_and_launch_only(monkeypatch, tmp_path):
    import plistlib
    from app import phone_app_catalog as catalog

    api, _ = client_for(monkeypatch, tmp_path)
    monkeypatch.setattr(phone.sys, "platform", "darwin")
    monkeypatch.delenv("PHONE_LAUNCH_DISCOVERED", raising=False)
    monkeypatch.setenv("PHONE_LAUNCH_APPS", "")
    roots = (tmp_path / "Applications",)
    location = roots[0] / "Example.app"
    (location / "Contents").mkdir(parents=True)
    metadata = location / "Contents" / "Info.plist"
    bundle = "com.example.NewApp"
    metadata.write_bytes(plistlib.dumps({"CFBundleIdentifier": bundle, "CFBundleName": "Example"}))
    monkeypatch.setattr(catalog, "roots", lambda: roots)
    monkeypatch.setattr(catalog, "_spotlight_output", lambda: b"")
    monkeypatch.setattr(catalog, "_cache", None)
    monkeypatch.setattr(catalog, "_locations", {})
    monkeypatch.setattr(phone, "_native_tailscale", lambda request: True)
    monkeypatch.setattr(phone.native, "get_backend", lambda: object())
    monkeypatch.setattr(phone.native, "enabled", lambda: True)
    monkeypatch.setattr(phone, "_allows_native", lambda app: True)
    monkeypatch.setattr(phone.native, "allowed_bundle", lambda app: bundle)
    commands = []

    class OpenProcess:
        async def wait(self):
            return 0

    async def open_app(*args, **kwargs):
        commands.append(args)
        return OpenProcess()

    monkeypatch.setattr(phone.asyncio, "create_subprocess_exec", open_app)
    path = "/api/phone/open"
    payload = {"bundle": bundle}
    assert api.post(path, headers=AUTH, json=payload).status_code == 403
    manual = api.get("/api/phone/app-catalog", headers=AUTH).json()
    assert manual["launch_mode"] == "allowlist"
    assert not manual["apps"][0]["launchable"]

    monkeypatch.setenv("PHONE_LAUNCH_DISCOVERED", "true")
    assert api.post(path, json=payload).status_code == 401
    assert api.post(path, headers=AUTH, json=payload).json() == {"ok": True}
    assert commands == [("/usr/bin/open", str(location))]
    assert bundle not in api.get("/api/phone/apps", headers=AUTH).json()["apps"]
    auto = api.get("/api/phone/app-catalog", headers=AUTH).json()
    assert auto["launch_mode"] == "discovered"
    assert any(app["bundle"] == bundle and app["launchable"] for app in auto["apps"])

    native_entry = api.get("/api/native/apps", headers=AUTH).json()["apps"][0]
    assert native_entry["launchable"] and not native_entry["native_eligible"]
    assert api.get("/api/native/stream", headers=AUTH, params={"app": bundle}).status_code == 403
    assert api.post(path, headers=AUTH, json={"bundle": "com.example.Unknown"}).status_code == 403
    assert api.post(path, headers=AUTH, json={"bundle": "/tmp/Unknown.app"}).status_code == 403

    # A stale catalog record must not open a swapped or uninstalled app.
    metadata.write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.example.OtherApp"}))
    assert api.post(path, headers=AUTH, json=payload).status_code == 403
    assert len(commands) == 1
    metadata.unlink()
    monkeypatch.setattr(catalog, "_cache", None)
    assert api.post("/api/phone/app-catalog/refresh", headers=AUTH).json()["apps"] == []
    assert bundle not in api.get("/api/phone/apps", headers=AUTH).json()["apps"]


def test_cancelled_app_launch_reaps_open_process(monkeypatch):
    monkeypatch.setattr(phone.sys, "platform", "darwin")
    monkeypatch.setenv("PHONE_APPS", "com.apple.Notes")
    results = []

    async def scenario():
        started = asyncio.Event()
        reaped = asyncio.Event()

        class OpenProcess:
            returncode = None

            async def wait(self):
                if self.returncode is not None:
                    reaped.set()
                    return self.returncode
                started.set()
                await asyncio.Future()

            def kill(self):
                self.returncode = -9

        proc = OpenProcess()

        async def open_app(*args, **kwargs):
            return proc

        monkeypatch.setattr(phone.asyncio, "create_subprocess_exec", open_app)
        monkeypatch.setattr(phone.phone_activity, "log_launch", lambda bundle, result, ms: results.append(result))
        monkeypatch.setattr(phone.audit, "record", lambda *args: None)
        task = asyncio.create_task(phone.phone_open(phone.AppOpen(bundle="com.apple.Notes"), None))
        await asyncio.wait_for(started.wait(), timeout=1)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("Cancellation must propagate")
        assert proc.returncode == -9 and reaped.is_set()

    asyncio.run(scenario())
    assert results == ["cancelled"]
