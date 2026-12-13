import plistlib
from pathlib import Path
from types import SimpleNamespace

from app import phone, phone_app_catalog as catalog
from tests.test_phone import AUTH, client_for


def app_bundle(root: Path, name: str, bundle: str, label: str) -> Path:
    path = root / name / "Contents" / "Info.plist"
    path.parent.mkdir(parents=True)
    path.write_bytes(plistlib.dumps({"CFBundleIdentifier": bundle, "CFBundleName": label}, fmt=plistlib.FMT_BINARY))
    return path


def test_read_app_metadata_dedup_and_no_symlink_follow(tmp_path):
    first, second, outside = (tmp_path / name for name in ("first", "second", "private"))
    notes = app_bundle(first, "Utilities/Notes.app", "com.apple.Notes", "Notes")
    app_bundle(second, "OtherNotes.app", "com.apple.Notes", "Duplicate")
    app_bundle(first, "Safari.app", "com.apple.Safari", "Safari")
    app_bundle(first, ".Hidden.app", "com.private.Hidden", "Hidden")
    app_bundle(notes.parent.parent, "Embedded.app", "com.private.Embedded", "Embedded")
    app_bundle(outside, "Secret.app", "com.private.Secret", "Secret")
    (first / "Link.app").symlink_to(outside / "Secret.app", target_is_directory=True)
    (first / "NestedLink").symlink_to(outside, target_is_directory=True)
    linked = first / "MetadataLink.app" / "Contents" / "Info.plist"
    linked.parent.mkdir(parents=True)
    linked.symlink_to(outside / "Secret.app" / "Contents" / "Info.plist")
    blocked = app_bundle(first, "Huge.app", "com.private.Huge", "Huge")
    blocked.write_bytes(b"0" * (catalog.MAX_PLIST + 1))
    apps, truncated = catalog.scan_app_roots((first, second))
    assert apps == (("com.apple.Notes", "Notes"), ("com.apple.Safari", "Safari"))
    assert truncated is False


def test_scan_limits_entries(monkeypatch, tmp_path):
    monkeypatch.setattr(catalog, "MAX_ENTRIES", 1)
    for name in ("one", "two", "three"):
        (tmp_path / name).write_text("not an app")
    assert catalog.scan_app_roots((tmp_path,)) == ((), True)


def test_refresh_never_scans_more_than_once_per_cooldown(monkeypatch):
    calls = []
    clock = [100.0]
    monkeypatch.setattr(catalog, "_cache", None)
    monkeypatch.setattr(catalog, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(catalog, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(catalog, "scan_app_roots", lambda roots, locations: (calls.append(roots) or ((), False)))
    monkeypatch.setattr(catalog, "_spotlight_output", lambda: b"")
    assert catalog.local_app_catalog() == ((), False, False)
    assert calls[0] == (Path("/Applications"), Path.home() / "Applications", Path("/System/Applications"))
    assert catalog.local_app_catalog(refresh=True) == ((), False, True)
    clock[0] += catalog.REFRESH_SECONDS
    assert catalog.local_app_catalog(refresh=True) == ((), False, False)
    assert len(calls) == 2


def test_authentication_and_catalog_never_grant_launch_permission(monkeypatch, tmp_path):
    client, _ = client_for(monkeypatch, tmp_path)
    calls = []
    def fake_scan(*, refresh=False):
        calls.append(refresh)
        return (("com.apple.Notes", "Notes"), ("com.apple.Terminal", "Terminal")), False, refresh
    monkeypatch.setattr(phone, "local_app_catalog", fake_scan)
    assert client.get("/api/phone/app-catalog").status_code == 401
    assert client.post("/api/phone/app-catalog/refresh").status_code == 401
    result = client.get("/api/phone/app-catalog", headers=AUTH)
    assert result.status_code == 200
    assert result.headers["Cache-Control"] == "no-store"
    assert result.json()["apps"] == [
        {"bundle":"com.apple.Notes", "name":"Notes", "launchable":True},
        {"bundle":"com.apple.Terminal", "name":"Terminal", "launchable":False},
    ]
    assert client.post("/api/phone/app-catalog/refresh", headers=AUTH).json()["cached"]
    assert calls == [False, True]
    assert client.post("/api/phone/open", headers=AUTH, json={"bundle":"com.apple.Terminal"}).status_code == 403
    assert client.get("/api/phone/apps", headers=AUTH).json() == {"apps": ["com.apple.Notes"]}
