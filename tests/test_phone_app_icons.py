import os
import plistlib
import struct
from collections import OrderedDict
from pathlib import Path
from types import SimpleNamespace

from app import phone, phone_app_catalog as catalog, phone_app_icons as icons
from tests.test_phone import AUTH, client_for


def write_app(root: Path, parts: tuple[str, ...], bundle="com.example.Studio", icon_name="Studio"):
    contents = root.joinpath(*parts, "Contents")
    resources = contents / "Resources"
    resources.mkdir(parents=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": bundle, "CFBundleName": "Studio", "CFBundleIconFile": icon_name,
    }, fmt=plistlib.FMT_BINARY))
    (resources / "Studio.icns").write_bytes(b"icns" + struct.pack("!I", 12) + b"test")
    return catalog.AppLocation(root, parts), resources


def test_spotlight_query_is_fixed_and_reads_nul_delimited_output(monkeypatch):
    reader, writer = os.pipe()
    os.write(writer, b"/Applications/Studio.app\0")
    os.close(writer)
    with os.fdopen(reader, "rb") as pipe:
        def fake_popen(argv, **kwargs):
            assert argv == ["/usr/bin/mdfind", "-0", catalog.SPOTLIGHT_QUERY]
            assert kwargs["shell"] is False
            return SimpleNamespace(stdout=pipe, poll=lambda: 0)
        monkeypatch.setattr(catalog.subprocess, "Popen", fake_popen)
        assert catalog._spotlight_output() == b"/Applications/Studio.app\0"


def test_spotlight_import_only_accepts_safe_locations(tmp_path):
    inside = tmp_path / "Applications"
    outside = tmp_path / "Other"
    location, _ = write_app(inside, ("Deep", "A", "B", "C", "D", "Studio.app"))
    other, _ = write_app(outside, ("Different.app",), "com.example.Different")
    helper, _ = write_app(inside, ("Deep", "A", "B", "C", "D", "Studio.app", "Inner.app"), "com.example.Helper")
    (inside / "Link.app").symlink_to(outside / "Different.app", target_is_directory=True)
    candidates = [inside.joinpath(*location.parts), outside.joinpath(*other.parts),
                  inside.joinpath(*helper.parts), inside / "Link.app", inside / ".." / "Other" / "Different.app"]
    raw = b"".join(os.fsencode(path) + b"\0" for path in candidates)
    assert list(catalog._spotlight_apps(raw, (inside,))) == [(("com.example.Studio", "Studio"), location)]
    assert list(catalog._spotlight_apps(os.fsencode(candidates[0]), (inside,))) == []


def test_icns_is_bounded_and_never_follows_resource_links(tmp_path):
    location, resources = write_app(tmp_path, ("Studio.app",))
    assert icons._read_icns("com.example.Studio", location).startswith(b"icns")
    assert icons._read_icns("com.example.Wrong", location) is None
    secret = tmp_path / "elsewhere.icns"
    secret.write_bytes((resources / "Studio.icns").read_bytes())
    (resources / "Studio.icns").unlink()
    (resources / "Studio.icns").symlink_to(secret)
    assert icons._read_icns("com.example.Studio", location) is None
    (resources / "Studio.icns").unlink()
    os.link(secret, resources / "Studio.icns")
    assert icons._read_icns("com.example.Studio", location) is None


def test_png_validation_and_sips_fixed_argv(monkeypatch):
    png = icons.PLACEHOLDER_PNG
    assert icons.valid_png(png)
    assert not icons.valid_png(png[:-1])
    assert not icons.valid_png(png + b"trailing")
    damaged = bytearray(png)
    damaged[-1] ^= 1
    assert not icons.valid_png(bytes(damaged))
    def fake_convert(argv, **kwargs):
        assert argv[:6] == ["/usr/bin/sips", "-s", "format", "png", "--resampleHeightWidthMax", "128"]
        assert Path(argv[6]).name == "input.icns"
        assert argv[7] == "--out" and Path(argv[8]).name == "output.png"
        assert Path(argv[6]).parent == Path(argv[8]).parent
        assert kwargs["shell"] is False and kwargs["timeout"] == 3
        assert Path(argv[6]).read_bytes() == b"fixture"
        Path(argv[8]).write_bytes(png)
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(icons.subprocess, "run", fake_convert)
    assert icons._convert_icns(b"fixture") == png


def test_icon_cache_ttl_and_authenticated_endpoint(monkeypatch, tmp_path):
    client, _ = client_for(monkeypatch, tmp_path)
    location, _ = write_app(tmp_path, ("Studio.app",))
    monkeypatch.setattr(icons, "app_location", lambda bundle: location if bundle == "com.example.Studio" else None)
    monkeypatch.setattr(icons, "_cache", OrderedDict())
    clock = [10.0]
    monkeypatch.setattr(icons, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    calls = []
    def convert(raw):
        calls.append(raw)
        return icons.PLACEHOLDER_PNG
    monkeypatch.setattr(icons, "_convert_icns", convert)
    path = "/api/phone/icon/com.example.Studio"
    assert client.get(path).status_code == 401 and calls == []
    result = client.get(path, headers=AUTH)
    assert result.status_code == 200
    assert result.headers["Content-Type"] == "image/png"
    assert result.headers["Cache-Control"] == "no-store"
    assert "img-src 'self' blob:" in result.headers["Content-Security-Policy"]
    assert result.content == client.get(path, headers=AUTH).content
    assert len(calls) == 1
    clock[0] += icons.ICON_TTL_SECONDS
    assert client.get(path, headers=AUTH).is_success and len(calls) == 2
    assert client.get("/api/phone/icon/unknown.bundle", headers=AUTH).content == icons.PLACEHOLDER_PNG
    assert client.get("/api/phone/icon/bad_identifier", headers=AUTH).status_code == 400
    assert client.post("/api/phone/open", headers=AUTH, json={"bundle":"com.example.Studio"}).status_code == 403


def test_extracts_nested_primary_icon_preserving_file_safety(tmp_path):
    location, resources = write_app(tmp_path, ("Studio.app",))
    plist = resources.parent / "Info.plist"
    metadata = plistlib.loads(plist.read_bytes())
    metadata.pop("CFBundleIconFile")
    metadata["CFBundleIcons"] = {"CFBundlePrimaryIcon": {
        "CFBundleIconFiles": ["../../private", "touch.png", "Studio"],
    }}
    plist.write_bytes(plistlib.dumps(metadata))
    assert list(icons._icon_files(metadata)) == ["Studio.icns", "AppIcon.icns"]
    assert icons._read_icns("com.example.Studio", location) == b"icns\0\0\0\x0ctest"
