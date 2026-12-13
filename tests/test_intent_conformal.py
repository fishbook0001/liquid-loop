"""保形预测与线性头的数学正确性测试。

只测数学，不测效果。效果在 experiments/intent_engine/train_head.py 里，
需要加载 embedding 模型，不适合放进 CI。

关键的一条是 test_coverage_matches_nominal：如果保形的分位数算错了，覆盖率
不会落在名义值附近，这是唯一能真正证伪实现的方式。
"""

from __future__ import annotations

import pytest

# numpy 为实验线性头 / 本测试样本生成的可选依赖；缺失时整模块跳过，不阻断其余测试收集。
np = pytest.importorskip("numpy")

from liquid_loop.intent import head
from liquid_loop.intent.conformal import (
    aps_scores,
    calibrate,
    decide,
    predict_set,
)


def _make(n, k=5, seed=0):
    """构造校准良好的样本：标签从预测概率里采样。"""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        z = rng.normal(size=k)
        p = np.exp(z) / np.exp(z).sum()
        y = int(rng.choice(k, p=p))
        out.append(({str(i): float(p[i]) for i in range(k)}, str(y)))
    return out


def test_calibrate_rejects_empty():
    with pytest.raises(ValueError):
        calibrate([], alpha=0.1)


def test_calibrate_rejects_bad_alpha():
    with pytest.raises(ValueError):
        calibrate(_make(10), alpha=0.0)


def test_small_sample_gives_infinity():
    """样本不足时不该给承诺，qhat 取无穷是正确行为而非缺陷。"""
    q = calibrate([({"a": 0.6, "b": 0.4}, "a")], alpha=0.1)
    assert q == float("inf")


def test_infinite_qhat_returns_all_classes():
    p = {"a": 0.5, "b": 0.3, "c": 0.2}
    assert predict_set(p, float("inf")) == ("a", "b", "c")


def test_coverage_matches_nominal():
    cal = _make(2000, seed=1)
    test = _make(2000, seed=2)
    q = calibrate(cal, alpha=0.10)
    cov = sum(y in predict_set(p, q) for p, y in test) / len(test)
    assert 0.85 < cov < 0.95, cov


def test_coverage_tighter_alpha_shrinks_or_grows_sets():
    """alpha 越小要求覆盖率越高，集合不该更小。"""
    cal = _make(500, seed=3)
    p = _make(1, seed=4)[0][0]
    s10 = predict_set(p, calibrate(cal, alpha=0.10))
    s30 = predict_set(p, calibrate(cal, alpha=0.30))
    assert len(s10) >= len(s30)


def test_aps_score_accumulates_to_true_class():
    p = {"a": 0.5, "b": 0.3, "c": 0.2}
    assert aps_scores(p, "c") == pytest.approx(1.0)
    assert aps_scores(p, "a") == pytest.approx(0.5)


def test_predict_set_sorted_desc():
    p = {"a": 0.1, "b": 0.7, "c": 0.2}
    s = predict_set(p, 0.95)
    assert list(s) == ["b", "c", "a"]


def test_decide_boundaries():
    assert decide(()) == "ask"
    assert decide(("a",)) == "act"
    assert decide(("a", "b", "c")) == "ask"
    assert decide(tuple("abcdef")) == "reject"
    assert decide(tuple("abcde"), max_ask=5) == "ask"


def test_head_probabilities_sum_to_one():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(60, 8))
    yi = rng.integers(0, 3, 60)
    W, b = head.fit(X, yi, 3, iters=200)
    p = head.probs(X[0], W, b, ["a", "b", "c"])
    assert abs(sum(p.values()) - 1.0) < 1e-9
    assert set(p) == {"a", "b", "c"}


def test_head_save_load_roundtrip(tmp_path):
    rng = np.random.default_rng(0)
    X = rng.normal(size=(30, 4))
    yi = rng.integers(0, 2, 30)
    W, b = head.fit(X, yi, 2, iters=100)
    d = tmp_path / "h.npz"
    head.save(d, W, b, ["x", "y"])
    W2, b2, cls = head.load(d)
    assert cls == ["x", "y"]
    assert np.allclose(W, W2)