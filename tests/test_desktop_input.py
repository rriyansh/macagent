from types import SimpleNamespace

import httpx
import pytest

from app import desktop_input as control, desktop_voice as voice


@pytest.mark.parametrize("command", [
    "click safari 100 100", "click finder -1 20", "move finder 1.5 2",
    "type finder 'secret'", "key textedit cmd+q", "key textedit return",
    "type textedit 'a\nb'", "type textedit ''", "position terminal",
])
def test_parser_rejects_unsupported_inputs(command):
    with pytest.raises(control.InputError):
        control.parse(command)


def test_explicit_confirmation_must_be_exact_and_never_dispatches_on_cancel(monkeypatch):
    class Backend:
        def check_permission(self):
            pass

        def execute(self, _):
            pytest.fail("must not dispatch")
    monkeypatch.setattr("builtins.input", lambda _: "go")
    assert control.interactive("click finder 50 30", backend=Backend(), wait=lambda _: pytest.fail("no delay")) ==         "Cancelled. Nothing sent."


def test_confirmation_precedes_short_handoff(monkeypatch):
    events = []
    backend = SimpleNamespace(
        check_permission=lambda: events.append("checked"),
        execute=lambda action: events.append(action) or "ok",
    )
    monkeypatch.setattr("builtins.input", lambda _: events.append("confirmed") or "GO")
    assert control.interactive('type textedit "Namaste Mac"', backend=backend, wait=events.append) == "ok"
    assert events == ["checked", "confirmed", 4, control.Action("type", "textedit", text="Namaste Mac")]


def fixture():
    engine = control.MacInput.__new__(control.MacInput)
    state = SimpleNamespace(bundle=control.APP["textedit"], modifiers=0, owner=42, denied=False, events=[])
    meta = {
        "app": {"AXFocusedWindow": "window", "AXFocusedUIElement": "editor"},
        "window": {"AXRole": "AXWindow", "AXSubrole": "AXStandardWindow"},
        "editor": {"AXRole": "AXTextArea", "AXParent": "window"},
        "unrelated": {"AXRole": "AXGroup", "AXParent": None},
    }
    running = SimpleNamespace(bundleIdentifier=lambda: state.bundle, processIdentifier=lambda: 42)
    workspace = SimpleNamespace(frontmostApplication=lambda: running)
    engine.kit = SimpleNamespace(NSWorkspace=SimpleNamespace(sharedWorkspace=lambda: workspace))
    engine.ax = SimpleNamespace(
        AXIsProcessTrusted=lambda: not state.denied,
        AXUIElementCreateApplication=lambda pid: "app",
        AXUIElementCreateSystemWide=lambda: "system",
        AXUIElementCopyAttributeValue=lambda e, a, _: (0, meta[e].get(a)),
        AXUIElementCopyElementAtPosition=lambda _e, _x, _y, _out: (0, "editor"),
        AXUIElementGetPid=lambda _, _out: (0, state.owner),
        AXUIElementSetAttributeValue=lambda e, a, v: state.events.append((e, a, v)) or 0,
    )
    engine.cg = SimpleNamespace(
        CGEventSourceFlagsState=lambda _: state.modifiers,
        kCGEventSourceStateCombinedSessionState=0, kCGEventFlagMaskCommand=1, kCGEventFlagMaskControl=2,
        kCGEventFlagMaskAlternate=4, kCGEventFlagMaskShift=8,
        CGRectContainsPoint=lambda _rect, pt: 0 <= pt[0] < 1000 and 0 <= pt[1] < 800,
        CGDisplayBounds=lambda _: (0, 0, 1000, 800), CGMainDisplayID=lambda: 1,
        CGEventCreateMouseEvent=lambda _s, kind, point, _b: (kind, point),
        kCGEventLeftMouseDown="down", kCGEventLeftMouseUp="up", kCGMouseButtonLeft=0,
        CGEventSetFlags=lambda _e, _bits: None,
        CGEventPostToPid=lambda pid, ev: state.events.append((pid, ev)),
        CGWarpMouseCursorPosition=lambda point: state.events.append(("warp", point)) or 0,
        CGEventCreateKeyboardEvent=lambda _s, code, down: (code, down),
    )
    return engine, meta, state


def test_click_and_key_are_sent_to_the_exact_target_pid():
    engine, _, state = fixture()
    assert "Click sent" in engine.execute(control.parse("click textedit 130 220"))
    assert "key sent" in engine.execute(control.parse("key textedit left"))
    assert state.events == [(42, ("down", (130, 220))), (42, ("up", (130, 220))), (42, (123, True)), (42, (123, False))]


def test_pointer_move_and_unicode_typing_do_not_use_clipboard():
    engine, _, state = fixture()
    engine.execute(control.parse("move textedit 130 220"))
    engine.execute(control.parse('type textedit "Bonjour नमस्ते"'))
    assert state.events == [("warp", (130, 220)), ("editor", "AXSelectedText", "Bonjour नमस्ते")]


@pytest.mark.parametrize("hazard,command", [
    ("other app", "click textedit 10 10"), ("other pid", "click textedit 10 10"),
    ("secure", "type textedit test"), ("dialog", "key textedit left"),
    ("out of screen", "move textedit 1200 10"), ("modifier", "key textedit left"),
    ("wrong window", "click textedit 10 10"), ("no permission", "click textedit 10 10"),
])
def test_input_stops_at_the_app_and_window_boundaries(hazard, command):
    engine, meta, state = fixture()
    if hazard == "other app":
        state.bundle = "com.apple.Terminal"
    if hazard == "other pid":
        state.owner = 55
    if hazard == "secure":
        meta["editor"]["AXSubrole"] = "AXSecureTextField"
    if hazard == "dialog":
        meta["window"]["AXSubrole"] = "AXDialog"
    if hazard == "modifier":
        state.modifiers = 1
    if hazard == "no permission":
        state.denied = True
    if hazard == "wrong window":
        engine.ax.AXUIElementCopyElementAtPosition = lambda *args: (0, "unrelated")
    with pytest.raises(control.InputError):
        engine.execute(control.parse(command))
    assert state.events == []


def test_voice_transcript_and_llm_output_cannot_enter_local_action_mode(monkeypatch):
    replies = iter(["/voice", "y", "/quit"])
    monkeypatch.setenv("VOICE_SPEAK", "false")
    monkeypatch.setattr("builtins.input", lambda _: next(replies))
    monkeypatch.setattr(voice, "record_voice", lambda: "/control click textedit 11 99")
    monkeypatch.setattr(voice, "ask", lambda *args: "/control key notes tab")
    monkeypatch.setattr(voice, "control_input", lambda _: pytest.fail("no local dispatch"))
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("no network request"))) as client:
        voice.session(client, voice.selected_route("local"))


def test_typed_control_is_not_sent_to_the_gateway(monkeypatch):
    replies = iter(["/control click textedit 11 99", "/quit"])
    dispatched = []
    monkeypatch.setattr("builtins.input", lambda _: next(replies))
    monkeypatch.setattr(voice, "ask", lambda *args: pytest.fail("no network call"))
    monkeypatch.setattr(voice, "control_input", lambda args: dispatched.append(args) or "test response")
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("no network request"))) as client:
        voice.session(client, voice.selected_route("local"))
    assert dispatched == ["click textedit 11 99"]
