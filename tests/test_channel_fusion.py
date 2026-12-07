"""分路归因与融合校准（CoHyDE 落点）测试。"""
import unittest

from liquid_loop.channel_fusion import ChannelCalibrator, score_channels
from liquid_loop.generative_recall import GenerativeRecall, _cjk_bigrams


class TestScoreChannels(unittest.TestCase):
    def test_channels_sum_to_total(self):
        term, gram, total = score_channels(
            "记忆 检索 赫布法则", {"记忆": 0.5}, None, cjk_weight=1.0)
        self.assertGreater(term, 0)
        self.assertEqual(gram, 0.0)
        self.assertAlmostEqual(total, term)

    def test_gram_channel_adds(self):
        cue = "记忆 检索"
        grams = __import__("collections").Counter(_cjk_bigrams(cue.lower()))
        term, gram, total = score_channels(
            "记忆检索机制", {}, grams, cjk_weight=1.0, bigrams=_cjk_bigrams)
        self.assertEqual(term, 0.0)
        self.assertGreater(gram, 0)
        self.assertAlmostEqual(total, gram)

    def test_old_behavior_preserved(self):
        """无 calibrator 时，新路径必须与旧公式逐位一致。"""
        import math
        mem = {"title": "记忆检索", "content": "赫布法则", "tags": ""}
        text = (str(mem["title"]) + " " + str(mem["content"]) + " " + str(mem["tags"])).lower()
        weights = {"记忆": 0.6, "赫布": 0.4}
        from collections import Counter
        grams = Counter(_cjk_bigrams("记忆 赫布"))
        legacy = 0.0
        for kw, w in weights.items():
            if kw in text:
                legacy += w * (1 + math.log(text.count(kw) + 1))
        if grams:
            mgrams = Counter(_cjk_bigrams(text))
            if mgrams:
                legacy += 1.0 * sum(min(c, mgrams[g]) for g, c in grams.items()) / sum(grams.values())
        term, gram, total = score_channels(text, weights, grams, 1.0, _cjk_bigrams)
        self.assertAlmostEqual(total, legacy, places=12)


class TestCalibrator(unittest.TestCase):
    def test_sample_gate(self):
        c = ChannelCalibrator(min_samples=3)
        c.observe("vague", 0.1, 0.9, True)
        c.observe("vague", 0.1, 0.9, True)
        self.assertEqual(c.weight, 1.0)  # 样本不足，不生效
        c.observe("vague", 0.1, 0.9, True)
        self.assertGreater(c.weight, 1.0)

    def test_raise_on_vague_gram_win(self):
        c = ChannelCalibrator(min_samples=1)
        rec = c.observe("vague", 0.0, 0.8, True)
        self.assertEqual(rec.action, "raise_gram")
        self.assertAlmostEqual(c.weight, 1.1)

    def test_lower_on_standard_gram_noise(self):
        c = ChannelCalibrator(min_samples=1)
        rec = c.observe("standard", 0.1, 0.9, False)
        self.assertEqual(rec.action, "lower_gram")
        self.assertAlmostEqual(c.weight, 0.9)

    def test_bounded(self):
        c = ChannelCalibrator(min_samples=1, step=0.5)
        for _ in range(10):
            c.observe("vague", 0, 1, True)
        self.assertEqual(c.weight, 2.0)
        for _ in range(10):
            c.observe("standard", 0, 1, False)
        self.assertEqual(c.weight, 0.2)

    def test_no_change_when_term_wins(self):
        c = ChannelCalibrator(min_samples=1)
        rec = c.observe("standard", 0.8, 0.2, False)
        self.assertEqual(rec.action, "no_change")
        self.assertEqual(c.weight, 1.0)


class TestRecallAttribution(unittest.TestCase):
    def test_attribution_recorded(self):
        engine = GenerativeRecall()
        memories = [{"id": "A", "title": "记忆检索", "content": "赫布法则", "tags": ""}]
        cue = engine.encode_cue("记忆 检索")
        from collections import Counter
        grams = Counter(_cjk_bigrams("记忆 检索"))
        engine.calculate_activation(memories[0], cue, grams)
        self.assertIn("A", engine.last_channel_scores)
        term, gram, total = engine.last_channel_scores["A"]
        self.assertAlmostEqual(total, term + gram)

    def test_raise_on_vague_term_failed(self):
        c = ChannelCalibrator(min_samples=1)
        rec = c.observe("vague", 0.7, 0.1, False)
        self.assertEqual(rec.action, "raise_gram")
        self.assertGreater(c.weight, 1.0)


if __name__ == "__main__":
    unittest.main()
