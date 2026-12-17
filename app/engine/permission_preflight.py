"""Normalize non-prompting reports from the pinned upstream doctor."""
from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from typing import Literal

State = Literal["ok", "missing", "not_determined"]
NAMES = {
    "screen recording": "screen_recording",
    "accessibility": "accessibility",
    "post events": "post_events",
    "input monitoring": "input_monitoring",
    "listen to input": "input_monitoring",
    "microphone": "microphone",
}
# Permissions a live/drive session cannot run without. Microphone is
# reported in the matrix (S15) but never required by preflight modes.
FIELDS = ("screen_recording", "accessibility", "post_events", "input_monitoring")
ERROR_CODES = {field: f"skydive_requires_{field}" for field in (*FIELDS, "microphone")}
AGGREGATE = "skydive_requires_permissions"
LOG = logging.getLogger(__name__)


def _doctor_rows(report: str) -> Iterable[tuple[str, str, str]]:
    for line in report.splitlines():
        match = re.fullmatch(r"(ok|MISS(?:ING)?)\s+([A-Za-z ]+?)(?:\s+\([^\r\n]*\))?\s*", line)
        if match:
            status, label = match.groups()
            yield label, status, ""


def permission_preflight(
    report: str | Iterable[tuple[str, str, str]], mode: str, *, log: bool = False,
) -> tuple[dict[str, State], str | None]:
    """Return a sanitized matrix and the refusal code, if any.

    Absent, unknown, and contradictory doctor entries are not verified.
    No OS calls or prompts are made here; callers supply the pinned probe's output.
    """
    states: dict[str, State] = {key: "not_determined" for key in (*FIELDS, "microphone")}
    seen: set[str] = set()
    for label, status, _ in _doctor_rows(report) if isinstance(report, str) else report:
        key = NAMES.get(label.strip().lower())
        if key is None:
            continue
        normalized = status.strip().lower()
        state: State = ("ok" if normalized == "ok" else
                        "missing" if normalized in {"miss", "missing", "denied"} else
                        "not_determined")
        states[key] = "not_determined" if key in seen else state
        seen.add(key)
    if mode == "dry_run":
        required = ()
    elif mode in {"guide", "preview"}:
        required = ("screen_recording", "accessibility")
    elif mode in {"drive", "background", "live"}:
        required = FIELDS
    else:
        raise ValueError("unsupported permission preflight mode")
    if log:
        LOG.info("Skydive permission matrix (%s): %s; microphone not asked", mode,
                 {key: states[key] for key in FIELDS})
    failed = [key for key in required if states[key] != "ok"]
    return states, (ERROR_CODES[failed[0]] if len(failed) == 1 else AGGREGATE if failed else None)
