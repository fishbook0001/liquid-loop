"""有界重规划闸的契约测试（TacoMAS 蒸馏落地）。

只测闸的判定，不测「效果」——效果不是单元测试能证明的。
"""
import unittest

from liquid_loop.bounded_replan import ReplanDecision, UnboundedReplan, bounded_replan
from liquid_loop.async_context_router import AsyncContextRouter


class TestBoundedReplan(unittest.TestCase):
    def test_initial_plan_is_not_an_edit(self):
        d = bounded_replan(None, (), 0, ["a", "b", "c"])
        self.assertIsInstance(d, ReplanDecision)  # 锁住声明的返回类型，不只断言字段
        self.assertTrue(d.ok)
        self.assertEqual(d.reason, "initial_plan")

    def test_too_fast_rejected(self):
        d = bounded_replan(0, ["a", "b"], 2, ["a", "c"], min_interval=4)
        self.assertFalse(d.ok)
        self.assertTrue(d.reason.startswith("replan_too_fast"))

    def test_too_many_changes_rejected(self):
        d = bounded_replan(0, ["a"], 8, ["a", "b", "c"], min_interval=4, max_changes=1)
        self.assertFalse(d.ok)
        self.assertTrue(d.reason.startswith("replan_too_many_changes"))
        self.assertEqual(d.edit_ops, 2)

    def test_single_birth_allowed_after_interval(self):
        d = bounded_replan(0, ["a"], 4, ["a", "b"])
        self.assertTrue(d.ok)
        self.assertEqual((d.added, d.removed), (("b",), ()))

    def test_single_swap_counts_as_one_edit(self):
        d = bounded_replan(0, ["a", "b"], 4, ["a", "c"])
        self.assertTrue(d.ok)
        self.assertEqual(d.edit_ops, 1)

    def test_same_plan_is_noop(self):
        d = bounded_replan(3, ["a", "b"], 4, ["b", "a", "a"])
        self.assertTrue(d.ok)
        self.assertEqual(d.reason, "no_change")

    def test_tick_regression_rejected(self):
        d = bounded_replan(8, ["a"], 3, ["a", "b"])
        self.assertFalse(d.ok)
        self.assertTrue(d.reason.startswith("tick_regressed"))

    def test_negative_bounds_rejected(self):
        with self.assertRaises(ValueError):
            bounded_replan(0, ["a"], 4, ["b"], min_interval=-1)


class TestRouterWiring(unittest.TestCase):
    def test_router_rejects_unbounded_replan(self):
        r = AsyncContextRouter(agent_id="doubao", min_interval=4, max_changes=1)
        r.publish_plan(0, "初始", ["整理桌面", "收纳盘子"])
        with self.assertRaises(UnboundedReplan):
            r.publish_plan(1, "急改", ["整理桌面", "叠毛巾", "倒垃圾"])
        self.assertEqual(r.frames[-1].tick, 0)

    def test_router_accepts_bounded_replan(self):
        r = AsyncContextRouter(agent_id="doubao", min_interval=4, max_changes=1)
        r.publish_plan(0, "初始", ["整理桌面", "收纳盘子"])
        frame = r.publish_plan(4, "改一处", ["整理桌面", "叠毛巾"])
        self.assertEqual(frame.tick, 4)
        self.assertEqual(r.frames[-1].items, ("整理桌面", "叠毛巾"))

    def test_force_is_explicit_override(self):
        r = AsyncContextRouter(agent_id="doubao", min_interval=4)
        r.publish_plan(0, "初始", ["a"])
        frame = r.publish_plan(1, "事故恢复", ["b"], force=True)
        self.assertEqual(frame.tick, 1)


if __name__ == "__main__":
    unittest.main()
