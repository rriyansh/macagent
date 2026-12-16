import unittest
from dataclasses import asdict

from app.live_session.action_gate import (
    Action,
    ActionGate,
    DecisionReason,
    DecisionStatus,
    Operation,
    SessionMode,
    Target,
)


class ActionGateTests(unittest.TestCase):
    def setUp(self):
        self.target = Target(11, 22, 33)
        self.other = Target(11, 22, 44)
        self.now = 100.0
        self.gate = ActionGate(SessionMode.ACT, self.target, clock=lambda: self.now)
        self.action = Action(Operation.TYPE, self.target, "private text")

    def test_guide_never_grants_approval_even_with_act_ticket(self):
        _, ticket = self.gate.request(self.action, self.target)
        guide = ActionGate(SessionMode.GUIDE, self.target)
        blocked, guide_ticket = guide.request(self.action, self.target)
        self.assertIsNone(guide_ticket)
        self.assertEqual(blocked.reason, DecisionReason.GUIDE_ONLY)
        self.assertEqual(guide.approve(ticket, self.action, self.target), blocked)

    def test_exact_approval_is_one_shot(self):
        waiting, ticket = self.gate.request(self.action, self.target)
        self.assertEqual(waiting.status, DecisionStatus.WAITING)
        granted = self.gate.approve(ticket, self.action, self.target)
        self.assertEqual(granted.status, DecisionStatus.ALLOWED)
        replay = self.gate.approve(ticket, self.action, self.target)
        self.assertEqual(replay.reason, DecisionReason.APPROVAL_MISMATCH)

    def test_text_change_invalidates_pending_approval(self):
        _, ticket = self.gate.request(self.action, self.target)
        modified = Action(Operation.TYPE, self.target, "different text")
        self.assertEqual(
            self.gate.approve(ticket, modified, self.target).reason,
            DecisionReason.APPROVAL_MISMATCH,
        )
        self.assertEqual(
            self.gate.approve(ticket, self.action, self.target).status, DecisionStatus.BLOCKED
        )

    def test_target_rechecked_at_approval_time(self):
        _, ticket = self.gate.request(self.action, self.target)
        self.assertEqual(
            self.gate.approve(ticket, self.action, self.other).reason,
            DecisionReason.WRONG_TARGET,
        )
        self.assertEqual(
            self.gate.approve(ticket, self.action, self.target).status, DecisionStatus.BLOCKED
        )

    def test_takeover_requires_resume_and_a_new_ticket(self):
        _, ticket = self.gate.request(self.action, self.target)
        self.gate.user_takeover()
        self.assertEqual(
            self.gate.approve(ticket, self.action, self.target).reason, DecisionReason.PAUSED
        )
        self.assertIsNone(self.gate.request(self.action, self.target)[1])
        self.gate.resume()
        self.assertEqual(
            self.gate.approve(ticket, self.action, self.target).status, DecisionStatus.BLOCKED
        )
        _, fresh = self.gate.request(self.action, self.target)
        self.assertEqual(
            self.gate.approve(fresh, self.action, self.target).status, DecisionStatus.ALLOWED
        )

    def test_risk_countdown_needs_explicit_confirmation_and_can_cancel(self):
        action = Action(Operation.REPLACE_FIXTURE_TEXT, self.target, "replacement")
        waiting, old = self.gate.request(action, self.target)
        self.assertEqual(waiting.reason, DecisionReason.COUNTDOWN)
        self.now = 102.999
        self.assertEqual(
            self.gate.approve(old, action, self.target).status, DecisionStatus.WAITING
        )
        self.gate.cancel()
        self.now = 103.0
        self.assertEqual(
            self.gate.approve(old, action, self.target).status, DecisionStatus.BLOCKED
        )
        _, new = self.gate.request(action, self.target)
        self.now = 106.0
        self.assertEqual(
            self.gate.approve(new, action, self.target).status, DecisionStatus.ALLOWED
        )

    def test_sensitive_or_unknown_operations_are_blocked(self):
        for operation in (
            Operation.CREDENTIAL,
            Operation.PAYMENT,
            Operation.SEND,
            Operation.DELETE,
            "type",
        ):
            with self.subTest(operation=operation):
                action = Action(operation, self.target)
                decision, receipt = self.gate.request(action, self.target)
                self.assertEqual(decision.status.value, "action_blocked_by_safety")
                self.assertEqual(decision.reason, DecisionReason.OPERATION_NOT_ALLOWED)
                self.assertIsNone(receipt)

    def test_outcome_only_contains_decision_metadata(self):
        decision, _ = self.gate.request(self.action, self.target)
        self.assertEqual(set(asdict(decision)), {"status", "reason"})
        self.assertNotIn(self.action.text, repr(self.action))


if __name__ == "__main__":
    unittest.main()
