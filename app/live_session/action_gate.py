"""Local, metadata-only authorization policy; this module performs no OS actions."""

from dataclasses import dataclass, field
from enum import Enum
from time import monotonic
from typing import Callable


class SessionMode(str, Enum):
    GUIDE = "guide"
    ACT = "act"


class Operation(str, Enum):
    FOCUS = "focus"
    CLICK = "click"
    TYPE = "type"
    REPLACE_FIXTURE_TEXT = "replace_fixture_text"
    CREDENTIAL = "credential"
    PAYMENT = "payment"
    SEND = "send"
    DELETE = "delete"


@dataclass(frozen=True)
class Target:
    """Session-bound process/window/element identity (not a title or label)."""

    process_id: int
    window_id: int
    element_id: int


@dataclass(frozen=True)
class Action:
    operation: Operation
    target: Target
    text: str = field(default="", repr=False)


class DecisionStatus(str, Enum):
    ALLOWED = "allowed"
    WAITING = "waiting"
    BLOCKED = "action_blocked_by_safety"


class DecisionReason(str, Enum):
    EXPLICIT_APPROVAL = "explicit_approval"
    COUNTDOWN = "countdown"
    GUIDE_ONLY = "guide_only"
    PAUSED = "paused"
    OPERATION_NOT_ALLOWED = "operation_not_allowed"
    WRONG_TARGET = "wrong_target"
    APPROVAL_MISMATCH = "approval_mismatch"


@dataclass(frozen=True)
class Decision:
    """Safe to record: intentionally omits content, identifiers and receipts."""

    status: DecisionStatus
    reason: DecisionReason


class ApprovalTicket:
    """Opaque, identity-compared handle issued by one gate instance."""

    __slots__ = ()


class ActionGate:
    """Local authorization state for a single supervised fixture session.

    The trusted caller supplies a fresh target observation, not a planner claim,
    and serializes UI/lifecycle events with authorization. Pointer movement from
    an OS hook is not implemented here. No API or executor is attached.
    """

    _ALLOWED = frozenset(
        {Operation.FOCUS, Operation.CLICK, Operation.TYPE, Operation.REPLACE_FIXTURE_TEXT}
    )
    _MIN_RISK_DELAY = 3.0

    def __init__(
        self,
        mode: SessionMode,
        approved_target: Target,
        *,
        clock: Callable[[], float] = monotonic,
    ):
        self._mode = mode
        self._target = approved_target
        self._clock = clock
        self._paused = False
        self._pending: tuple[ApprovalTicket, Action, float] | None = None

    def user_takeover(self) -> None:
        self._paused = True
        self.cancel()

    def resume(self) -> None:
        """Trusted UI only. Resuming never resurrects an approval."""
        self.cancel()
        self._paused = False

    def cancel(self) -> None:
        self._pending = None

    def _denial(self, action: Action, observed_target: Target) -> Decision | None:
        reason = None
        if self._mode is not SessionMode.ACT:
            reason = DecisionReason.GUIDE_ONLY
        elif self._paused:
            reason = DecisionReason.PAUSED
        elif not isinstance(action.operation, Operation) or action.operation not in self._ALLOWED:
            reason = DecisionReason.OPERATION_NOT_ALLOWED
        elif self._target != observed_target or action.target != observed_target:
            reason = DecisionReason.WRONG_TARGET
        return Decision(DecisionStatus.BLOCKED, reason) if reason is not None else None

    def request(
        self, action: Action, observed_target: Target
    ) -> tuple[Decision, ApprovalTicket | None]:
        """Stage one exact action; a new proposal invalidates an old one."""
        self.cancel()
        denial = self._denial(action, observed_target)
        if denial is not None:
            return denial, None
        risk = action.operation is Operation.REPLACE_FIXTURE_TEXT
        delay = self._MIN_RISK_DELAY if risk else 0.0
        receipt = ApprovalTicket()
        self._pending = (receipt, action, self._clock() + delay)
        return (
            Decision(
                DecisionStatus.WAITING,
                DecisionReason.COUNTDOWN if risk else DecisionReason.EXPLICIT_APPROVAL,
            ),
            receipt,
        )

    def approve(
        self, receipt: ApprovalTicket, action: Action, observed_target: Target
    ) -> Decision:
        """Trusted user's confirmation only; grant exactly once and never execute."""
        denial = self._denial(action, observed_target)
        if denial is not None:
            self.cancel()
            return denial
        if self._pending is None:
            return Decision(DecisionStatus.BLOCKED, DecisionReason.APPROVAL_MISMATCH)
        pending_receipt, pending_action, not_before = self._pending
        if receipt is not pending_receipt or action != pending_action:
            self.cancel()
            return Decision(DecisionStatus.BLOCKED, DecisionReason.APPROVAL_MISMATCH)
        if self._clock() < not_before:
            return Decision(DecisionStatus.WAITING, DecisionReason.COUNTDOWN)
        self.cancel()
        return Decision(DecisionStatus.ALLOWED, DecisionReason.EXPLICIT_APPROVAL)
