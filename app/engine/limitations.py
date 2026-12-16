"""Limitations surfaced - waiting on app, exact missing permission."""
from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from ..engine.permission_preflight import permission_preflight, FIELDS, ERROR_CODES, AGGREGATE


def enabled() -> bool:
    return os.getenv("SKYDIVE_LIMITATIONS_SURFACED", "off") == "on"


class LimitationType(str, Enum):
    WAITING_ON_APP = "waiting_on_app"
    MISSING_PERMISSION = "missing_permission"
    SLOW_NETWORK = "slow_network"
    MODEL_UNAVAILABLE = "model_unavailable"
    UNKNOWN = "unknown"


@dataclass
class Limitation:
    type: LimitationType
    message: str
    details: Optional[str] = None
    actionable: bool = False
    suggested_action: Optional[str] = None
    name: Optional[str] = None  # e.g., permission name for missing_permission


def detect_limitations(
    doctor_output: str | None = None,
    mode: str = "live",
    app_responsive: bool = True,
    model_ready: bool = True,
    network_latency_ms: int = 0,
) -> list[Limitation]:
    limitations = []
    
    if not enabled():
        return limitations
    
    # Check permissions
    if doctor_output:
        states, error = permission_preflight(doctor_output, mode, log=False)
        missing = [f for f in FIELDS if states.get(f) != "ok"]
        if missing:
            for field in missing:
                limitations.append(Limitation(
                    type=LimitationType.MISSING_PERMISSION,
                    message=f"Missing permission: {field.replace('_', ' ').title()}",
                    details=f"Required for {mode} mode",
                    actionable=True,
                    suggested_action=f"Grant {field.replace('_', ' ')} in System Settings > Privacy & Security",
                    name=field,
                ))
    
    # Check app responsiveness
    if not app_responsive:
        limitations.append(Limitation(
            type=LimitationType.WAITING_ON_APP,
            message="Waiting on app to respond",
            details="Target application is not responding to input events",
            actionable=True,
            suggested_action="Bring the target app to front and ensure it's not frozen",
        ))
    
    # Check model availability
    if not model_ready:
        limitations.append(Limitation(
            type=LimitationType.MODEL_UNAVAILABLE,
            message="Local model not ready",
            details="Ollama model is loading or unavailable",
            actionable=True,
            suggested_action="Wait for model to load or check Ollama status",
        ))
    
    # Check network latency
    if network_latency_ms > 5000:
        limitations.append(Limitation(
            type=LimitationType.SLOW_NETWORK,
            message="High network latency detected",
            details=f"Latency: {network_latency_ms}ms",
            actionable=True,
            suggested_action="Check network connection or use local provider",
        ))
    
    return limitations


def get_primary_limitation(limitations: list[Limitation]) -> Optional[Limitation]:
    """Get the most critical limitation to surface."""
    priority = {
        LimitationType.MISSING_PERMISSION: 1,
        LimitationType.WAITING_ON_APP: 2,
        LimitationType.MODEL_UNAVAILABLE: 3,
        LimitationType.SLOW_NETWORK: 4,
        LimitationType.UNKNOWN: 5,
    }
    if not limitations:
        return None
    return min(limitations, key=lambda l: priority.get(l.type, 99))


if __name__ == "__main__":
    doctor = "ok   Screen Recording\nMISS   Accessibility\nok   Post events\nMISS   Input Monitoring"
    limits = detect_limitations(doctor, app_responsive=False, model_ready=True)
    for l in limits:
        print(f"{l.type}: {l.message} - {l.suggested_action}")
    primary = get_primary_limitation(limits)
    print(f"Primary: {primary.message if primary else 'None'}")
