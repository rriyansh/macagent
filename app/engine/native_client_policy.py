"""Fail-closed policy for the opt-in Open Skydive native client session."""
from __future__ import annotations

import re
from dataclasses import dataclass

MODES = frozenset({"guide", "background", "drive"})
PROVIDER = "ollama:qwen2.5vl:3b"
CLIENT_PACKETS = frozenset({
    "media.frame.meta", "client.state", "computer.command.results",
    "computer.input.nack", "confirm.reply", "ax.result", "ax.elements", "draw.event",
})
SHOW = frozenset({"say", "done", "wait", "inspect", "point_at", "el_point", "circle",
                  "arrow", "highlight", "clear", "draw", "answer", "el_answer"})
ACTIVE = frozenset({"el_press", "el_type"})
BUNDLE = re.compile(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+){2,}", re.ASCII)
WIRE_SHOW = frozenset({"say", "done", "wait", "inspect", "point", "circle", "arrow",
                       "highlight", "clear", "draw", "answer", "box", "label", "marker",
                       "underline", "ellipse", "note", "erase"})
READ_ONLY = re.compile(r"\bread[ -]only\b|\bdo not (?:act|click|type)\b|\bno (?:clicks|typing|input)\b", re.I)
SENSITIVE = re.compile(
    r"password|passcode|secret|credential|token|sensitive|wallet|keychain|login|sign\s*in|"
    r"send|share|publish|post|upload|delete|erase|remove|reset|pay|buy|purchase|checkout|"
    r"terminal|console|shell|admin|install|system\s*settings", re.I,
)


def clean(value: str, limit: int) -> bool:
    return type(value) is str and 0 < len(value) <= limit and value == value.strip() and value.isprintable()


@dataclass(frozen=True)
class NativePolicy:
    mode: str
    target: str
    permit: bool = False
    button: str | None = None
    field: str | None = None
    text: str | None = None

    def __post_init__(self):
        if self.mode not in MODES or not BUNDLE.fullmatch(self.target) or SENSITIVE.search(self.target):
            raise ValueError("skydive_native_invalid_target_or_mode")
        if self.mode == "guide" and self.permit:
            raise ValueError("skydive_native_guide_never_acts")
        if self.permit != bool(self.button or self.field):
            raise ValueError("skydive_native_requires_action_scope")
        if bool(self.field) != bool(self.text):
            raise ValueError("skydive_native_requires_field_and_text")
        for v in (self.button, self.field, self.text):
            if v is not None and (not clean(v, 100) or SENSITIVE.search(v)):
                raise ValueError("skydive_native_sensitive_or_invalid_scope")

    def valid_session(self, data: dict) -> bool:
        return (
            data.get("mode") == self.mode and data.get("target_app") == self.target
            and data.get("capture") == "app" and data.get("confirmations", True) is True
            and data.get("platform", "macos") == "macos"
            and (data.get("drive_consent") is True) == (self.mode == "drive")
        )

    def check_wire(self, commands, grant):
        """Enforce the same boundary at the last hop, including upstream fast paths."""
        if not isinstance(commands, list) or len(commands) != 1 or not isinstance(commands[0], dict):
            return False
        item = commands[0]
        line = item.get("line")
        if item.get("mode") != self.mode or not clean(line, 2000) or "image" in item:
            return False
        verb = line.split(maxsplit=1)[0]
        if verb in WIRE_SHOW:
            return True
        return bool(
            self.permit and grant and verb in {"press", "click", "type"}
            and (item.get("cmd_id"), line, item.get("element")) == grant
        )

    def classify(self, cmd) -> str:
        v = cmd.verb
        if v in SHOW:
            return "show"
        if not self.permit or self.mode == "guide" or v not in ACTIVE:
            return "block"
        target = cmd.args.get("element")
        if not isinstance(target, dict) or target.get("enabled", True) is not True or not cmd.args.get("table"):
            return "block"
        values = [target.get(key) for key in ("role", "subrole", "title", "label", "placeholder", "id")]
        if any(isinstance(value, str) and SENSITIVE.search(value) for value in values):
            return "block"
        if target.get("secure") or target.get("is_secure"):
            return "block"
        name = next((value for value in values[2:] if isinstance(value, str) and value.strip()), None)
        role = target.get("role")
        if v == "el_press" and self.button and role == "AXButton" and name == self.button:
            return "approve"
        if (v == "el_type" and self.field and role in {"AXTextField", "AXTextArea"}
                and name == self.field and cmd.args.get("text") == self.text):
            return "approve"
        return "block"


def private_cli(client: str, url: str, mode: str, target: str, timeout: int) -> list[str]:
    args = [client, "connect", "--brain", url, "--mode", mode, "--target-app", target,
            "--capture", "app", "--overlay", "--fps", "1", "--confirmations", "on",
            "--tts", "off", "--once", str(timeout)]
    if mode == "drive":
        args += ["--drive-consent", "--interrupt-on-input", "yes", "--pointer-tolerance", "sensitive"]
    return args
