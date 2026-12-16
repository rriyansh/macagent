"""Permission matrix in UI - Screen Recording, Accessibility, Post events, Input Monitoring, Microphone."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

from ..engine.permission_preflight import permission_preflight, FIELDS, ERROR_CODES, AGGREGATE


ALL_FIELDS = FIELDS + ("microphone",)


def enabled() -> bool:
    return os.getenv("SKYDIVE_PERMISSION_MATRIX", "off") == "on"


@dataclass
class PermissionStatus:
    name: str
    display_name: str
    status: str  # ok, missing, not_determined
    error_code: Optional[str] = None
    how_to_grant: Optional[str] = None


PERMISSION_INFO = {
    "screen_recording": {
        "display_name": "Screen Recording",
        "how_to_grant": "System Settings > Privacy & Security > Screen & System Audio Recording",
    },
    "accessibility": {
        "display_name": "Accessibility",
        "how_to_grant": "System Settings > Privacy & Security > Accessibility",
    },
    "post_events": {
        "display_name": "Post Events",
        "how_to_grant": "System Settings > Privacy & Security > Accessibility (enable for input posting)",
    },
    "input_monitoring": {
        "display_name": "Input Monitoring",
        "how_to_grant": "System Settings > Privacy & Security > Input Monitoring",
    },
    "microphone": {
        "display_name": "Microphone",
        "how_to_grant": "System Settings > Privacy & Security > Microphone",
    },
}


def get_permission_matrix(doctor_output: str, mode: str = "live") -> list[PermissionStatus]:
    """Get permission matrix with typed errors and how-to-grant hints."""
    if not enabled():
        return []
    
    states, error = permission_preflight(doctor_output, mode, log=False)
    
    matrix = []
    for field in ALL_FIELDS:
        info = PERMISSION_INFO.get(field, {})
        status = states.get(field, "not_determined")
        perm_status = PermissionStatus(
            name=field,
            display_name=info.get("display_name", field),
            status=status,
            error_code=ERROR_CODES.get(field) if status != "ok" else None,
            how_to_grant=info.get("how_to_grant") if status != "ok" else None,
        )
        matrix.append(perm_status)
    
    return matrix


def get_missing_permissions(matrix: list[PermissionStatus]) -> list[str]:
    return [p.name for p in matrix if p.status == "missing"]


def get_aggregate_error(matrix: list[PermissionStatus]) -> Optional[str]:
    missing = get_missing_permissions(matrix)
    if not missing:
        return None
    if len(missing) == 1:
        return ERROR_CODES[missing[0]]
    return AGGREGATE


if __name__ == "__main__":
    doctor = "ok   Screen Recording\nok   Accessibility\nMISS   Post Events\nMISS   Input Monitoring"
    matrix = get_permission_matrix(doctor, "live")
    for p in matrix:
        print(f"{p.display_name}: {p.status} - {p.error_code} - {p.how_to_grant}")
    print(f"Missing: {get_missing_permissions(matrix)}")
    print(f"Aggregate: {get_aggregate_error(matrix)}")
