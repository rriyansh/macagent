import asyncio

import httpx

from app import phone
from app.phone_launcher_setup import resolve, write_preset


def test_preset_resolves_only_unambiguous_local_names():
    ids, missing = resolve((
        ("com.microsoft.VSCode", "Code"), ("com.brave.Browser", "Brave Browser"),
        ("com.one.ChatGPT", "ChatGPT"), ("com.two.ChatGPT", "ChatGPT"),
        ("bad", "Ollama"), ("com.other.Tool", "Some other tool"),
    ))
    assert ids == ("com.brave.Browser", "com.microsoft.VSCode")
    assert {"ChatGPT", "Ollama"} <= set(missing)


def test_preset_updates_only_launch_config(tmp_path):
    env = tmp_path / ".env"
    env.write_text("PHONE_APPS=com.apple.Notes\nPHONE_LAUNCH_APPS=com.old.App\n")
    write_preset(env, ("com.brave.Browser",))
    assert env.read_text() == "PHONE_APPS=com.apple.Notes\nPHONE_LAUNCH_APPS=com.brave.Browser\n"
    assert env.stat().st_mode & 0o777 == 0o600


def test_extra_launch_allowlist_does_not_grant_menu_actions(monkeypatch):
    monkeypatch.setenv("PHONE_TOKEN", "a" * 64)
    monkeypatch.setenv("PHONE_APPS", "com.apple.Safari")
    monkeypatch.setenv("PHONE_LAUNCH_APPS", "com.apple.Notes,*")
    headers = {"Authorization": "Bearer " + "a" * 64}

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=phone.app),
                                     base_url="http://test") as client:
            assert (await client.get("/api/phone/apps", headers=headers)).json() == {
                "apps": ["com.apple.Notes", "com.apple.Safari"]
            }
            assert (await client.get("/api/phone/actions?bundle=com.apple.Notes", headers=headers)).status_code == 403
            assert (await client.post("/api/phone/open", json={"bundle": "com.apple.Notes"})).status_code == 401

    asyncio.run(exercise())
