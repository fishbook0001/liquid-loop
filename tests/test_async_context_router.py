"""async_context_router 单元测试（unittest，零依赖）。"""
import unittest

from liquid_loop.async_context_router import (
    AsyncContextRouter,
    PlanCache,
    PlanFrame,
    phase_offset,
)


class TestPlanCache(unittest.TestCase):
    def test_fifo_keeps_latest_frames(self):
        cache = PlanCache(max_frames=2)
        cache.append(PlanFrame(0, "a", ("x",)))
        cache.append(PlanFrame(8, "b", ("y",)))
        cache.append(PlanFrame(16, "c", ("z",)))
        self.assertEqual([f.tick for f in cache.frames], [8, 16])

    def test_same_tick_replaces(self):
        cache = PlanCache(max_frames=2)
        cache.append(PlanFrame(8, "old", ("old",)))
        cache.append(PlanFrame(8, "new", ("new",)))
        self.assertEqual(len(cache), 1)
        self.assertEqual(cache.latest().summary, "new")

    def test_empty_cache_falls_back(self):
        cache = PlanCache()
        routed = cache.route("现在先叠毛巾")
        self.assertTrue(routed.fallback)
        self.assertEqual(routed.note, "no_plan_cache")
        self.assertEqual(routed.selected, ())


class TestAsyncContextRouter(unittest.TestCase):
    def setUp(self):
        self.router = AsyncContextRouter(agent_id="doubao", max_frames=6, top_k=3)
        self.router.publish_plan(0, "初始规划：先清理桌面", ["整理桌面", "收纳盘子", "叠毛巾"])
        self.router.publish_plan(8, "更新规划：先处理毛巾", ["叠毛巾", "整理桌面"])

    def test_route_selects_relevant_item(self):
        routed = self.router.route("现在先叠毛巾，再整理桌面")
        self.assertFalse(routed.fallback)
        self.assertEqual(routed.selected[0], "叠毛巾")
        self.assertIn("整理桌面", routed.selected)
        self.assertGreater(len(routed.queries), 0)
        self.assertAlmostEqual(sum(routed.weights), 1.0, places=6)

    def test_route_does_not_require_slow_call(self):
        routed = self.router.route("叠毛巾")
        self.assertEqual(routed.frame_tick, 8)
        self.assertFalse(routed.fallback)

    def test_route_empty_items_falls_back(self):
        router = AsyncContextRouter(agent_id="doubao")
        router.publish_plan(0, "空计划", [])
        routed = router.route("叠毛巾")
        self.assertTrue(routed.fallback)
        self.assertEqual(routed.note, "plan_cache_empty_items")

    def test_phase_offset(self):
        self.assertEqual(phase_offset(9, ratio=8), 1)
        self.assertEqual(phase_offset(9, ratio=8, offset=3), 4)
        with self.assertRaises(ValueError):
            phase_offset(1, ratio=0)


if __name__ == "__main__":
    unittest.main()
