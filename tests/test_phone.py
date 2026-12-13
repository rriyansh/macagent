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
