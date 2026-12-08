"""eval_governance 三原语契约测试（来源 HKUDS/Game-Anything · 军师 junshi_doubao_20261208_03）。"""
import unittest

from liquid_loop.eval_governance import split_tasks, detect_leak, check_exempt, pair_arms


class SplitTasksTest(unittest.TestCase):
    def test_deterministic_and_disjoint(self):
        tasks = [{"id": f"t{i}"} for i in range(20)]
        train1, held1 = split_tasks(tasks, ratio=0.2, seed=7)
        train2, held2 = split_tasks(tasks, ratio=0.2, seed=7)
        self.assertEqual([t["id"] for t in train1], [t["id"] for t in train2])
        self.assertEqual([t["id"] for t in held1], [t["id"] for t in held2])
        self.assertEqual(len(held1), 4)
        self.assertEqual(detect_leak(train1, held1), [])

    def test_heldout_never_empty_on_tiny_set(self):
        _, held = split_tasks([{"id": "a"}, {"id": "b"}, {"id": "c"}], ratio=0.2)
        self.assertEqual(len(held), 1)

    def test_rejects_duplicate_ids(self):
        with self.assertRaises(ValueError):
            split_tasks([{"id": "a"}, {"id": "a"}])

    def test_rejects_empty_and_bad_ratio(self):
        with self.assertRaises(ValueError):
            split_tasks([])
        with self.assertRaises(ValueError):
            split_tasks([{"id": "a"}, {"id": "b"}], ratio=1.5)


class DetectLeakTest(unittest.TestCase):
    def test_finds_overlap(self):
        self.assertEqual(detect_leak([{"id": "a"}, {"id": "b"}], [{"id": "b"}]), ["b"])

    def test_clean_split_has_no_leak(self):
        self.assertEqual(detect_leak([{"id": "a"}], [{"id": "b"}]), [])


class CheckExemptTest(unittest.TestCase):
    def test_flags_missing_reason(self):
        fails = check_exempt([
            {"field": "G1", "status": "pass"},
            {"field": "G2", "status": "not_applicable"},
        ])
        self.assertEqual(len(fails), 1)
        self.assertEqual(fails[0]["field"], "G2")

    def test_flags_placeholder_reason(self):
        fails = check_exempt([{"field": "G3", "status": "不适用", "reason": "待定"}])
        self.assertEqual(len(fails), 1)

    def test_accepts_substantive_reason(self):
        self.assertEqual(
            check_exempt([{"field": "G4", "status": "n/a",
                           "reason": "该报告不含量化数据，A/B 段按协议豁免"}]),
            [],
        )


class PairArmsTest(unittest.TestCase):
    def test_improved_when_all_pairs_win(self):
        res = pair_arms(range(5), lambda c: 1, lambda c: 0, lambda v: v)
        self.assertEqual(res["decision"], "improved")
        self.assertEqual(res["deltas"], [1.0] * 5)

    def test_no_effect_when_confounded(self):
        res = pair_arms(range(6), lambda c: 1, lambda c: 1, lambda v: v)
        self.assertEqual(res["decision"], "no_effect")

    def test_insufficient_sample_below_min_pairs(self):
        res = pair_arms(range(3), lambda c: 1, lambda c: 0, lambda v: v)
        self.assertEqual(res["decision"], "insufficient_sample")

    def test_degraded_when_mechanism_hurts(self):
        res = pair_arms(range(6), lambda c: 0, lambda c: 1, lambda v: v)
        self.assertEqual(res["decision"], "degraded")


if __name__ == "__main__":
    unittest.main()
