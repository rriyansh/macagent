from app import phone
from tests.test_phone import AUTH, client_for


def test_status_is_read_only_and_allowlisted(monkeypatch, tmp_path):
    api, _ = client_for(monkeypatch, tmp_path)
    url = "/api/phone/app-status"
    assert api.get(url, params={"bundle":"com.apple.Notes"}).status_code == 401
    assert api.get(url, params={"bundle":"com.apple.Terminal"}, headers=AUTH).status_code == 403
    if phone.sys.platform != "darwin":
        assert api.get(url, params={"bundle":"com.apple.Notes"}, headers=AUTH).json() == {
            "bundle":"com.apple.Notes", "running":None,
        }
    called = []
    async def fixture(bundle):
        called.append(bundle)
        return True
    monkeypatch.setattr(phone, "native_app_running", fixture)
    monkeypatch.setattr(phone.sys, "platform", "darwin")
    assert api.get(url, params={"bundle":"com.apple.Notes"}, headers=AUTH).json()["running"]
    assert called == ["com.apple.Notes"]
    assert api.post(url, json={"bundle":"com.apple.Notes"}, headers=AUTH).status_code == 405
