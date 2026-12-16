import json

import httpx
import pytest

from app import desktop_input as control, desktop_voice as voice
from app.guided_input import parse_proposal


def test_proposal_is_one_typed_action_with_verbatim_unicode():
    raw = json.dumps({"kind": "type", "app": "textedit", "text": "Namaste दोस्त"})
    assert parse_proposal(raw, "Text Edit mein Namaste दोस्त type kar do") == control.Action(
        "type", "textedit", text="Namaste दोस्त"
    )
    assert parse_proposal('{"kind":"none"}', "switch something unclear") is None
    assert parse_proposal('{"kind":"move","app":"finder","x":30,"y":40}', "move Finder 30 40") == control.Action(
        "move", "finder", 30, 40
    )


@pytest.mark.parametrize("raw,user_text", [
    ('[{"kind":"click","app":"finder","x":10,"y":20}]', "click Finder 10 20"),
    ('{"kind":"click","kind":"move","app":"finder","x":10,"y":20}', "click Finder 10 20"),
    ('{"kind":"shell","app":"finder","cmd":"echo test"}', "execute in Finder"),
    ('{"kind":"click","app":"safari","x":10,"y":20}', "click Safari 10 20"),
    ('{"kind":"click","app":"finder","x":10,"y":20}', "click TextEdit 10 20"),
    ('{"kind":"click","app":"finder","x":10,"y":20}', "click the button in Finder"),
    ('{"kind":"click","app":"finder","x":10,"y":20}', "click Finder -10 20"),
    ('{"kind":"click","app":"finder","x":true,"y":20}', "click Finder 1 20"),
    ('{"kind":"type","app":"textedit","text":"unrequested"}', "TextEdit mein Hello likho"),
    ('{"kind":"type","app":"textedit","text":"Hello","run":true}', "TextEdit mein Hello likho"),
    ('{"kind":"key","app":"notes","key":"return"}', "Notes return"),
    ('{"kind":"key","app":"notes","key":"tab"}', "Notes left"),
    ('{"kind":"move","app":"finder","x":10,"y":20}', "Finder 10 20 and 30 40"),
])
def test_model_output_cannot_broaden_permissions(raw, user_text):
    with pytest.raises(control.InputError):
        parse_proposal(raw, user_text)


def test_hosted_turn_does_not_contact_provider_without_plan(monkeypatch):
    monkeypatch.setenv("KILO_API_KEY", "fixture")
    monkeypatch.setattr("builtins.input", lambda _: "GO")
    monkeypatch.setattr(voice, "review_action", lambda _: pytest.fail("no dispatch"))
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("no network"))) as client:
        voice.guided_turn(client, voice.selected_route("kilo"), "Type Hello in TextEdit")


def test_provider_output_goes_through_local_go_gate(monkeypatch):
    sent = []
    inputs = iter(["PLAN", "no"])
    monkeypatch.setenv("KILO_API_KEY", "fixture")
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))

    def transport(request):
        data = json.loads(request.content)
        assert "tools" not in data
        assert isinstance(data["messages"][-1]["content"], str)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"kind":"type","app":"textedit","text":"Hello"}'}}]})

    class Backend:
        def check_permission(self):
            pass

        def execute(self, action):
            sent.append(action)

    monkeypatch.setattr(voice, "review_action", lambda action: control.review_action(
        action, backend=Backend(), wait=lambda _: pytest.fail("must not wait")
    ))
    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        voice.guided_turn(client, voice.selected_route("kilo"), "Type Hello in TextEdit")
    assert sent == []


def test_cancel_during_handoff_prevents_dispatch(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: "GO")

    class Backend:
        def check_permission(self):
            pass

        def execute(self, action):
            pytest.fail("must not dispatch")

    def interrupt(_):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        control.review_action(control.parse("click textedit 11 22"), backend=Backend(), wait=interrupt)


def test_only_explicit_guide_voice_requests_a_proposal(monkeypatch):
    inputs = iter(["/guide-voice", "/voice", "y", "/quit"])
    proposed = []
    monkeypatch.setenv("VOICE_SPEAK", "false")
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))
    monkeypatch.setattr(voice, "record_voice", lambda: "In TextEdit type Hello")
    monkeypatch.setattr(voice, "guided_turn", lambda client, route, request: proposed.append(request))
    monkeypatch.setattr(voice, "ask", lambda *args: '{"kind":"type","app":"textedit","text":"Hello"}')
    monkeypatch.setattr(voice, "review_action", lambda _: pytest.fail("regular answers cannot dispatch"))
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("no network"))) as client:
        voice.session(client, voice.selected_route("local"))
    assert proposed == ["In TextEdit type Hello"]
