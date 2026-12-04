"""审批决策账本落地测试（蒸馏 LoopForge #09 / 2026-12-03）。

真实 import liquid_loop.approval_ledger 与 liquid_loop.session，不使用 mock。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from liquid_loop.approval_ledger import (  # noqa: E402
    ApprovalLedger, ApprovalDenied, StaleApproval,
)
from liquid_loop.guard import confirm_gate_with_ledger  # noqa: E402
from liquid_loop.session import RunGate, StaleRun  # noqa: E402


class TestApprovalLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.led = ApprovalLedger(root=self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def _open(self, **kw):
        args = dict(session_id="s1", node_id="merge", attempt=1,
                    policy="restricted", allowed_approvers=["alice"],
                    admin_approvers=["root"], cancel_scope=["build", "test"],
                    action="merge_main")
        args.update(kw)
        return self.led.open(**args)

    def test_approve_by_allowed_approver(self):
        ticket = self._open()
        rec = self.led.decide(ticket.ticket_id, "alice", "approve", "看过了")
        self.assertEqual(rec.status, "approved")
        self.assertEqual(rec.approver_id, "alice")
        self.assertEqual(rec.attempt, 1)
        self.assertTrue(rec.decided_at)

    def test_unauthorized_approver_denied(self):
        ticket = self._open()
        with self.assertRaises(ApprovalDenied):
            self.led.decide(ticket.ticket_id, "bob", "approve")

    def test_platform_admin_only(self):
        ticket = self._open(policy="platform_admin", allowed_approvers=["alice"])
        with self.assertRaises(ApprovalDenied):
            self.led.decide(ticket.ticket_id, "alice", "approve")
        rec = self.led.decide(ticket.ticket_id, "root", "approve")
        self.assertEqual(rec.status, "approved")

    def test_stale_attempt_rejected(self):
        first = self._open(attempt=1)
        self._open(attempt=2)
        with self.assertRaises(StaleApproval):
            self.led.decide(first.ticket_id, "alice", "approve")

    def test_reject_requires_reason_and_cancels_siblings(self):
        ticket = self._open()
        with self.assertRaises(ValueError):
            self.led.decide(ticket.ticket_id, "alice", "reject", "")
        rec = self.led.decide(ticket.ticket_id, "alice", "reject", "diff 有注入")
        self.assertEqual(rec.status, "rejected")
        self.assertEqual(rec.cancelled_nodes, ["build", "test"])

    def test_duplicate_decide_is_stale(self):
        ticket = self._open()
        self.led.decide(ticket.ticket_id, "alice", "approve")
        with self.assertRaises(StaleApproval):
            self.led.decide(ticket.ticket_id, "alice", "approve")

    def test_persistence_roundtrip(self):
        ticket = self._open()
        self.led.decide(ticket.ticket_id, "alice", "approve")
        reloaded = ApprovalLedger(root=self.root)
        rec = reloaded.get(ticket.ticket_id)
        self.assertIsNotNone(rec)
        self.assertEqual(rec.status, "approved")
        self.assertEqual(rec.approver_id, "alice")

    def test_direct_push_is_bypass_not_approve(self):
        rec = self.led.mark_direct_push("s1", "merge", "alice", "hotfix",
                                        attempt=2, action="merge_main")
        self.assertEqual(rec.status, "bypassed")
        self.assertTrue(rec.gate_bypassed)
        self.assertEqual(rec.decision, "direct_push")

    def test_direct_push_requires_reason(self):
        with self.assertRaises(ValueError):
            self.led.mark_direct_push("s1", "merge", "alice", "")

    def test_confirm_gate_with_ledger(self):
        ticket = self._open()
        self.assertFalse(confirm_gate_with_ledger("merge_main", self.led, ticket.ticket_id))
        self.led.decide(ticket.ticket_id, "alice", "approve")
        self.assertTrue(confirm_gate_with_ledger("merge_main", self.led, ticket.ticket_id))
        self.assertFalse(confirm_gate_with_ledger("other_action", self.led, ticket.ticket_id))

    def test_confirm_gate_bypass_requires_flag(self):
        rec = self.led.mark_direct_push("s1", "merge", "alice", "hotfix",
                                        attempt=2, action="merge_main")
        self.assertFalse(confirm_gate_with_ledger("merge_main", self.led, rec.ticket_id))
        self.assertTrue(confirm_gate_with_ledger(
            "merge_main", self.led, rec.ticket_id, allow_bypass=True))

    def test_run_gate_generation_guard(self):
        rg = RunGate(root=self.root)
        gen = rg.begin_run("s1")
        ticket = rg.begin_approval(
            self.led, "s1", "merge", 1, gen, action="merge_main",
            allowed_approvers=["alice"], admin_approvers=["root"],
        )
        rg.begin_run("s1")  # 新 run 取代旧 run
        with self.assertRaises(StaleRun):
            rg.decide_approval(self.led, "s1", ticket.ticket_id, gen, "alice", "approve")

    def test_run_gate_approval_flow(self):
        rg = RunGate(root=self.root)
        gen = rg.begin_run("s1")
        ticket = rg.begin_approval(
            self.led, "s1", "merge", 1, gen, action="merge_main",
            allowed_approvers=["alice"], admin_approvers=["root"],
        )
        self.assertFalse(rg.approval_gate(self.led, ticket.ticket_id, "merge_main"))
        rg.decide_approval(self.led, "s1", ticket.ticket_id, gen, "alice", "approve")
        self.assertTrue(rg.approval_gate(self.led, ticket.ticket_id, "merge_main"))


if __name__ == "__main__":
    unittest.main()
