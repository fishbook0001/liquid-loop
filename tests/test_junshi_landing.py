"""军师 20261204_02 三条候选的本地回归测试（unittest，零 pytest 依赖）。"""
import shutil
import tempfile
import unittest
from pathlib import Path

from liquid_loop.approval_ledger import estimate_confidence
from liquid_loop.audit import AuditChain
from liquid_loop.procedural_memory import ProceduralRegistry


class TestJunshiLanding(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.reg = ProceduralRegistry(self.root)
        for sid, tag in [("read", "read file"), ("patch", "patch code"), ("test", "run test")]:
            self.reg.admit(sid, [tag], f"invoke {tag} with evidence", "evidence:ok")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_joint_edits_applies_edges_and_rejects_cycle(self):
        ok = self.reg.apply_joint_edits(
            {"read": {"task_tags": ["read", "file"]}},
            [{"from": "read", "to": "patch", "kind": "requires"},
             {"from": "patch", "to": "test", "kind": "requires"}],
        )
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["edges_applied"], 2)
        bad = self.reg.apply_joint_edits(
            {}, [{"from": "test", "to": "read", "kind": "requires"}])
        self.assertFalse(bad["ok"])
        self.assertIn("requires_cycle", bad["conflicts"])

    def test_confidence_drops_on_failure_and_cycle(self):
        clean = estimate_confidence([
            {"id": "a", "summary": "read", "status": "ok", "evidence": "file:1"},
            {"id": "b", "summary": "patch", "status": "ok", "evidence": "diff:1",
             "depends_on": ["a"]},
            {"id": "c", "summary": "test", "status": "ok", "evidence": "pass:1",
             "depends_on": ["b"]},
        ])
        self.assertGreaterEqual(clean["confidence"], 0.8)
        broken = estimate_confidence([
            {"id": "a", "summary": "read", "status": "ok", "evidence": "file:1"},
            {"id": "b", "summary": "patch", "status": "error", "depends_on": ["a"]},
        ])
        self.assertLessEqual(broken["confidence"], 0.6)
        self.assertIn("b", broken["unsupported"])

    def test_reasoning_rejects_visible_action_args(self):
        audit = AuditChain(str(self.root / "audit.log"))
        blocked = audit.append_reasoning(
            "fix failing test", "run_test", ["because test failed, reproduce first"], {})
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["reason"], "action_args_visible")
        ok = audit.append_reasoning(
            "fix failing test", "run_test", ["because test failed, reproduce first"], None)
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["hindsight_guard"], "args_hidden")


if __name__ == "__main__":
    unittest.main()
