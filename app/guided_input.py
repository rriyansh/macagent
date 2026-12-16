"""Turn a model suggestion into a single, validated input proposal, never an action."""
from __future__ import annotations

import json
import re
import shlex

from .desktop_input import APP, Action, InputError, parse


PLAN_INSTRUCTION = (
    "Propose at most one action from this schema. Return one raw JSON object only. "
    '{"kind":"none"} if ambiguous, unsupported, or asked for more than one action. '
    'For a pointer action: {"kind":"move" or "click","app":"finder" or "notes" or "textedit",'
    '"x":integer,"y":integer}. Only use the exact two coordinates specified by the user. '
    'For an arrow/Tab: {"kind":"key","app":"notes" or "textedit","key":"left" or "right" or "up" or "down" or "tab"}. '
    'For text: {"kind":"type","app":"notes" or "textedit","text":"verbatim text from request"}. '
    "The user must name the app. Never guess context. Never return shell commands or filenames to execute. "
    "Nothing you return executes automatically."
)


def quick_action(request: str) -> Action | None:
    """Handle strict, explicitly named commands locally before asking a model."""
    if len(request) > 600:
        return None
    # Canonical control syntax uses the same app scope and checks as live.
    try:
        action = parse(request)
    except InputError:
        return None
    # Pointer reading and other non-planner actions stay in /control.
    return action if action.kind in {"move", "click", "key", "type"} else None


def _unique(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate member")
        value[key] = item
    return value


def parse_proposal(raw: str, request: str) -> Action | None:
    if len(raw) > 1000:
        raise InputError("Model proposal was too large. Nothing sent.")
    try:
        data = json.loads(raw, object_pairs_hook=_unique)
    except (ValueError, RecursionError) as exc:
        raise InputError("Model didn't return a single action. Nothing sent.") from exc
    if data == {"kind": "none"}:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("kind"), str) or not isinstance(data.get("app"), str):
        raise InputError("Invalid model proposal. Nothing sent.")
    kind, app = data["kind"], data["app"]
    app_name_pattern = r"text\s*edit" if app == "textedit" else app
    if app not in APP or not re.search(r"(?<!\w)" + app_name_pattern + r"(?!\w)", request, re.IGNORECASE):
        raise InputError("The proposal must target an explicitly named supported app.")
    if kind in {"click", "move"} and set(data) == {"kind", "app", "x", "y"}:
        xy = [data["x"], data["y"]]
        if not all(type(item) is int for item in xy):
            raise InputError("Pointer coordinates must be whole numbers.")
        # Do not infer global screen coordinates from resized screenshots or unknown display geometry.
        coordinates = re.findall(r"(?<![\w.+-])(?:0|[1-9][0-9]{0,4})(?![\w.])", request)
        if coordinates != [str(item) for item in xy]:
            raise InputError("Provide two exact coordinates from the local position command.")
        return parse(shlex.join([kind, app, str(xy[0]), str(xy[1])]))
    if kind == "key" and set(data) == {"kind", "app", "key"} and isinstance(data["key"], str):
        key = data["key"]
        if key not in {"tab", "left", "right", "up", "down"} or not re.search(
            r"\b" + key + r"\b", request, re.IGNORECASE
        ):
            raise InputError("Name an explicit arrow or Tab key.")
        return parse(shlex.join([kind, app, key]))
    if kind == "type" and set(data) == {"kind", "app", "text"} and isinstance(data["text"], str):
        text = data["text"]
        if not text or text not in request:
            raise InputError("Text must be present verbatim in your request.")
        return parse(shlex.join([kind, app, text]))
    raise InputError("Unsupported action or extra model fields. Nothing sent.")
