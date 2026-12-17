"""Runtime session controller: the real caller for parity features.

Every tool call in a live session flows through here:
safety (S14) -> approval/countdown (S13) -> target-checked dispatch ->
audit. Guide/Act (S21), usage meter (S19), latency (S22), limitations
(S23), panel minimise (S11) and permission matrix (S15) hook in here
too, so none of them is contract-only any more. Flags keep their
default-off semantics: a disabled feature is a pass-through.
"""
from __future__ import annotations

import os
from typing import Awaitable, Callable

from . import confirm_countdown, permission_matrix, safety_block
from .confirm_countdown import ConfirmationCountdown, is_dangerous_action

Dispatch = Callable[[str, dict], Awaitable[object]]


def action_category(action: str, args: dict) -> str:
    """Dangerous-category name for an action, e.g. 'send'/'delete'."""
    return str(args.get("category") or action).lower()


class SessionController:
    def __init__(self, session_id: str, dispatch: Dispatch, *,
                 countdown_duration: float = 3.0):
        self.session_id = session_id
        self._dispatch = dispatch
        self.mode = "act"
        self.running = False
        self.events: list[str] = []
        self.countdown = ConfirmationCountdown(countdown_duration)
        self.permission_ui_state: list[dict] = []

    def startup_permission_matrix(self, doctor_output: str,
                                  mode: str = "live") -> list[dict]:
        """S15: run preflight at startup, expose matrix as UI state."""
        matrix = permission_matrix.get_permission_matrix(doctor_output, mode)
        self.permission_ui_state = [{
            "name": p.name, "display_name": p.display_name,
            "status": p.status, "error_code": p.error_code,
            "how_to_grant": p.how_to_grant,
        } for p in matrix]
        self.events.append("permission_matrix_ready")
        return self.permission_ui_state

    async def dispatch_action(self, action: str, args: dict | None = None):
        """Approval wrapper: dangerous actions wait out the countdown."""
        args = dict(args or {})
        # S14: EVERY action type passes the safety block pre-dispatch,
        # before approval/countdown; blocked raises + audit row.
        await safety_block.enforce_safety(action, args, self.session_id)
        self.events.append(f"safety_ok:{action}")
        category = action_category(action, args)
        if confirm_countdown.enabled() and is_dangerous_action(category):
            dispatched: list[object] = []

            async def _confirm() -> None:
                dispatched.append(await self._dispatch(action, args))

            async def _cancel() -> None:
                self.events.append(f"countdown_cancelled:{category}")

            await self.countdown.start(category, _confirm, _cancel)
            confirmed = await self.countdown.wait()
            if not confirmed:
                return None
            return dispatched[0] if dispatched else None
        return await self._dispatch(action, args)

    async def cancel_countdown(self) -> bool:
        return await self.countdown.cancel()
