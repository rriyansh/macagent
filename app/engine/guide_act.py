"""Guide and Act modes - Guide draws/explains, Act executes after approval."""
from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum

from ..native.backend import NativeError


def enabled() -> bool:
    return os.getenv("SKYDIVE_GUIDE_ACT", "off") == "on"


class Mode(str, Enum):
    GUIDE = "guide"
    ACT = "act"


@dataclass(frozen=True)
class GuideAction:
    """A Guide-mode explanation; it never executes anything."""

    description: str
    overlay_shapes: list[dict] | None = None  # Shapes to draw on overlay
    wait_for_user: bool = True


@dataclass(frozen=True)
class ActAction:
    """A pending Act-mode action awaiting the approval gate."""

    action: str
    args: dict
    requires_approval: bool = True


class GuideActController:
    def __init__(self, session_id: str):
        self.session_id = session_id
        self.mode = Mode.GUIDE
        self.pending_guide: GuideAction | None = None
        self.pending_act: ActAction | None = None

    def set_mode(self, mode: Mode) -> None:
        self.mode = mode

    async def guide(self, description: str, overlay_shapes: list[dict] | None = None,
                    wait_for_user: bool = True) -> GuideAction:
        if not enabled():
            raise NativeError("skydive_guide_act_disabled")
        action = GuideAction(description, overlay_shapes, wait_for_user)
        self.pending_guide = action
        return action

    async def act(self, action: str, args: dict, requires_approval: bool = True) -> ActAction:
        """Queue an action for approval; queuing never executes it."""
        if not enabled():
            raise NativeError("skydive_guide_act_disabled")
        if self.mode != Mode.ACT:
            raise NativeError("skydive_act_mode_required")
        act_action = ActAction(action, args, requires_approval)
        self.pending_act = act_action
        return act_action

    def approve_pending_act(self) -> ActAction | None:
        """Release the pending action through the approval gate, once."""
        pending, self.pending_act = self.pending_act, None
        return pending

    def reject_pending_act(self) -> ActAction | None:
        """Discard the pending action without executing it."""
        pending, self.pending_act = self.pending_act, None
        return pending


# Registry for session controllers
_controllers: dict[str, GuideActController] = {}


def get_controller(session_id: str) -> GuideActController:
    if session_id not in _controllers:
        _controllers[session_id] = GuideActController(session_id)
    return _controllers[session_id]


def remove_controller(session_id: str) -> None:
    _controllers.pop(session_id, None)


if __name__ == "__main__":
    import asyncio
    async def main():
        controller = get_controller("test")
        print(f"Mode: {controller.mode}")
        controller.set_mode(Mode.ACT)
        print(f"Mode: {controller.mode}")
    asyncio.run(main())
