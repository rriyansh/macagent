"""Regression tests for the read-only phone workspace browser."""
from tests.test_phone import AUTH, client_for


def test_browse_and_preview_without_widening_edits(monkeypatch, tmp_path):
    api, root = client_for(monkeypatch, tmp_path)
    folder = root / "Drafts"
    folder.mkdir()
    (folder / "rough.py").write_text("print('preview, not execution')")
    (folder / ".env").write_text("SECRET=fixture")
    (folder / "odd.exe").write_bytes(b"wrong type")
    (folder / "runnable.py").write_text("example")
    (folder / "runnable.py").chmod(0o700)
    assert api.get("/api/phone/files").status_code == 401
    assert api.get("/api/phone/files", headers=AUTH).json()["entries"] == [
        {"kind": "directory", "name": "Drafts", "size": None}
    ]
    listing = api.get("/api/phone/files", params={"directory": "Drafts"}, headers=AUTH)
    assert listing.status_code == 200
    assert [(e["name"], e["kind"]) for e in listing.json()["entries"]] == [("rough.py", "text")]
    preview = api.get("/api/phone/file", params={"name": "Drafts/rough.py"}, headers=AUTH)
    assert preview.json()["content"] == "print('preview, not execution')"
    rejected = api.post("/api/phone/file", headers=AUTH, json={
        "name": "Drafts/rough.py", "content": "x", "revision": preview.json()["revision"], "approved": True,
    })
    assert rejected.status_code == 400


def test_no_parent_or_symlink_navigation(monkeypatch, tmp_path):
    api, root = client_for(monkeypatch, tmp_path)
    target = tmp_path / "outside"
    target.mkdir()
    (target / "private.md").write_text("outside")
    (root / "link").symlink_to(target, target_is_directory=True)
    for path in ("..", "/outside", "link", "link/..", "a//b", ".hidden"):
        response = api.get("/api/phone/files", params={"directory": path}, headers=AUTH)
        assert response.status_code in (400, 404)
        assert "private.md" not in response.text
    assert api.get("/api/phone/file", params={"name": "link/private.md"}, headers=AUTH).status_code == 404
