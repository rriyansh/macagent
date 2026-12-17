"""Runtime session controller: the real caller for parity features.

Every tool call in a live session flows through here:
safety (S14) -> approval/countdown (S13) -> target-checked dispatch ->
audit. Guide/Act (S21), usage meter (S19), latency (S22), limitations
(S23), panel minimise (S11) and permission matrix (S15) hook in here
too, so none of them is contract-only any more. Flags keep their
default-off semantics: a disabled feature is a pass-through.
"""
from __future__ import annotations

import asyncio
import os
from typing import Awaitable, Callable

from . import (confirm_countdown, floating_panel, guide_act,
               latency, limitations, minimize_not_stop,
               overlay, permission_matrix, safety_block, usage_meter)
from .confirm_countdown import ConfirmationCountdown, is_dangerous_action
from .. import audit
from ..native.backend import NativeError

Dispatch = Callable[[str, dict], Awaitable[object]]


def action_category(action: str, args: dict) -> str:
    """Dangerous-category name for an action, e.g. 'send'/'delete'."""
    return str(args.get("category") or action).lower()


class SessionController:
    def __init__(self, session_id: str, dispatch: Dispatch, *,
                 countdown_duration: float = 3.0,
                 usage_config=None, clock=None):
        self.session_id = session_id
        self._dispatch = dispatch
        self.mode = "act"
        self.running = False
        self.events: list[str] = []
        self.countdown = ConfirmationCountdown(countdown_duration)
        self.permission_ui_state: list[dict] = []
        self._panel_manager = floating_panel.PanelManager(session_id)
        self._panel_sender = None
        self._visibility = minimize_not_stop.PanelVisibilityManager(session_id)
        self.usage = usage_meter.UsageMeter(session_id, usage_config, clock=clock)
        self.paused = False
        self.guide_act = guide_act.GuideActController(session_id)
        self.overlay = overlay.OverlayManager(session_id)
        self.latency = latency.LatencyTracker(session_id, clock=clock)
        self._seen_frame = False
        self._seen_action = False
        self.limitation_events: list[dict] = []

    def on_frame(self, dropped: bool = False) -> None:
        """S22: capture loop reports every frame (incl. drops)."""
        if not latency.enabled():
            return
        if not self._seen_frame:
            self._seen_frame = True
            self.latency.mark_first_frame()
        self.latency.mark_frame(dropped=dropped)

    def surface_limitations(self, doctor_output=None, mode="live",
                            app_responsive=True, model_ready=True,
                            network_latency_ms=0) -> list[dict]:
        """S23: emit typed limitation events to UI state."""
        found = limitations.detect_limitations(
            doctor_output, mode, app_responsive, model_ready,
            network_latency_ms)
        events = [{"type": item.type.value, "message": item.message,
                   "name": item.name, "actionable": item.actionable,
                   "suggested_action": item.suggested_action,
                   "error_code": (f"skydive_requires_{item.name}"
                                  if item.name else None)}
                  for item in found]
        for event in events:
            self.events.append(f"limitation:{event['type']}")
        self.limitation_events = events
        return events

    async def check_target_app(self, probe, timeout_s: float = 2.0) -> bool:
        """Slow target app -> typed waiting_on_app event."""
        try:
            await asyncio.wait_for(probe(), timeout_s)
            return True
        except (asyncio.TimeoutError, TimeoutError):
            self.surface_limitations(app_responsive=False)
            return False

    def persist_latency(self, path=None):
        sample = self.latency.record_sample()
        latency.save_samples([sample], path=path)
        return sample

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.guide_act.set_mode(guide_act.Mode(mode))

    async def guide(self, description: str, shapes: list | None = None):
        """S21 Guide: draw overlay + explain, dispatch zero input."""
        action = await self.guide_act.guide(description, shapes)
        for shape in shapes or []:
            self.overlay.add_shape(shape)
        self.events.append("guide_draw")
        return action

    async def act(self, action: str, args: dict | None = None,
                  approved: bool = False):
        """S21 Act: dispatch exactly once, only after approval."""
        if self.mode != "act":
            raise NativeError("skydive_act_mode_required")
        await self.guide_act.act(action, args or {})
        if not approved:
            self.guide_act.reject_pending_act()
            raise NativeError("input_approval_missing")
        pending = self.guide_act.approve_pending_act()
        return await self.dispatch_action(pending.action, pending.args)

    def tick_usage(self) -> list[int]:
        """S19: called once per second of session time by the loop."""
        if not usage_meter.enabled():
            return []
        notices = self.usage.update_time()
        self._apply_soft_pause()
        return notices

    def _apply_soft_pause(self) -> None:
        if self.usage.is_paused() and not self.paused:
            self.paused = True
            self.events.append("usage_soft_pause")
            try:
                audit.record("usage_soft_pause", {"session": self.session_id},
                             "low", True, 0, "desktop", run_id=self.session_id)
            except OSError:
                pass

    def attach_panel(self, sender=None) -> None:
        self._panel_sender = sender

    def start_session(self) -> None:
        self.running = True
        self._visibility.set_task_running(True)

    def close_panel(self) -> dict:
        """S11: panel X hides/minimises; the task keeps running."""
        self._visibility.set_visibility(
            minimize_not_stop.PanelVisibility.MINIMIZED)
        controller = floating_panel.PanelController(
            self._panel_manager, sender=self._panel_sender)
        controller.minimize()
        self.events.append("panel_closed_task_continues")
        return self.panel_ui_state()

    def panel_ui_state(self) -> dict:
        return {"visible": self._visibility.is_visible(),
                "minimized": self._visibility.is_minimized(),
                "task_running": self.running,
                "running_indicator_visible": self.running}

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
        if guide_act.enabled() and self.mode == "guide":
            raise NativeError("guide_mode_no_input",
                              "Guide mode never dispatches input")
        if usage_meter.enabled():
            if self.paused:
                raise NativeError("usage_soft_pause",
                                  "Session soft-paused by usage meter")
            self.usage.record_action()
            self._apply_soft_pause()
        # S14: EVERY action type passes the safety block pre-dispatch,
        # before approval/countdown; blocked raises + audit row.
        await safety_block.enforce_safety(action, args, self.session_id)
        self.events.append(f"safety_ok:{action}")
        if latency.enabled():
            if not self._seen_action:
                self._seen_action = True
                self.latency.mark_first_action()
            self.latency.mark_action()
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
