"""A/B 自适应判据契约测试。

钉住四条不变量:
  1. 精确二项：5/5 显著、4/5 不显著（旧正态近似会误判 improved）
  2. 零差剔除：不计入胜负，全零 → no_effect
  3. 自适应补样：方向为正但不显著 → insufficient_sample + 给出还差几对
  4. 序贯 α 摊薄：looks 越多阈值越严，同一数据不会被反复"看一眼"刷过
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from liquid_loop.ab_adaptive import (      # noqa: E402
    adaptive_judge, binom_sf, evidence_confidence, judge_evidence,
    needed_pairs, sign_test,
)


def test_binom_exact_values():
    assert binom_sf(5, 5) == 0.03125          # 1/32
    assert abs(binom_sf(4, 5) - 0.1875) < 1e-9
    assert binom_sf(0, 5) == 1.0
    assert binom_sf(6, 5) == 0.0


def test_sign_test_drops_zeros():
    st = sign_test([1, 1, 0, -1, 1])
    assert (st["positive"], st["negative"], st["zero"]) == (3, 1, 1)
    assert st["n_eff"] == 4 and st["n_total"] == 5


def test_five_of_five_is_significant():
    out = adaptive_judge([1, 1, 1, 1, 1])
    assert out["decision"] == "improved"

    out = adaptive_judge([-1, -1, -1, -1, -1])
    assert out["decision"] == "degraded"


def test_four_of_five_not_significant_but_continues():
    """旧 verdict() 会给 4/5 判 improved（正态 CI 全正）；新判据必须不放行。"""
    out = adaptive_judge([1, 1, 1, 1, -1])
    assert out["decision"] == "insufficient_sample"
    assert out["continue"] is True
    assert out["p_value"] > out["alpha_adj"]
    assert out["needed_pairs"] > 5


def test_all_zero_is_no_effect_not_improved():
    out = adaptive_judge([0, 0, 0, 0, 0])
    assert out["decision"] == "no_effect"
    assert out["continue"] is False


def test_zero_variance_negative_is_degraded():
    """全负且 sd=0：旧实现半宽为 0，也不该被当成任何正向。"""
    out = adaptive_judge([-1, -1, -1, -1, -1, -1, -1])
    assert out["decision"] == "degraded"


def test_needed_pairs_monotone_and_capped():
    assert needed_pairs(1.0, 0.05, 3) == 5      # 3/3 再攒到 5/5
    assert needed_pairs(0.8, 0.05, 5, max_pairs=40) == 8     # 8 对 7 胜即可判
    assert needed_pairs(0.7, 0.05, 5, max_pairs=40) == 29    # 弱效应要多攒
    assert needed_pairs(0.6, 0.05, 5, max_pairs=40) is None  # 0.6 胜率判不出
    assert needed_pairs(0.0, 0.05, 5) is None


def test_max_looks_caps_alpha_dilution():
    """looks 不封顶会让越看越判不出；封 4 次是硬约束。"""
    out = adaptive_judge([1] * 30 + [-1] * 10)   # 40 对，looks 原始=8
    assert out["looks"] == 4
    assert abs(out["alpha_adj"] - 0.0125) < 1e-9


def test_lower_is_better_flips():
    out = adaptive_judge([-2, -1, -3, -1, -2], higher_is_better=False)
    assert out["decision"] == "improved"


def test_sequential_alpha_tightens_with_looks():
    # 10 对里 8 胜：looks=2 → α'=0.025，单侧 p=0.0548 不显著
    out = adaptive_judge([1] * 8 + [-1] * 2)
    assert out["looks"] == 2
    assert abs(out["alpha_adj"] - 0.025) < 1e-9
    assert out["decision"] == "insufficient_sample"


def test_judge_evidence_two_shapes():
    strong = judge_evidence({"deltas": [1, 1, 1, 1, 1]})
    assert strong["decision"] == "improved" and strong["evidence_strength"] == "strong"

    declared = judge_evidence({"pairs": 7, "decision": "improved"})
    assert declared["decision"] == "improved"
    assert declared["evidence_strength"] == "declared"

    weak = judge_evidence({"pairs": 7, "decision": "retain"})
    assert weak["decision"] == "insufficient_sample"
    assert weak["evidence_strength"] == "weak"


def test_judge_evidence_rejects_non_dict():
    assert judge_evidence("nope")["decision"] == "insufficient_sample"


def test_evidence_confidence_unified_scale():
    """统一口径：1 − 符号检验 p。旧 min(n/5,1) 在 n=5 就给满分。"""
    assert evidence_confidence(0, 0) == 0.0
    assert evidence_confidence(1) == 0.5
    assert evidence_confidence(5) == 0.96875
    assert evidence_confidence(5) < 1.0          # 5 条不等于"确定"
    assert evidence_confidence(4, 1) == 0.8125   # 有反证就掉下来
    # 单调不减且不饱和到 1.0（cap 之上同级，属预期饱和）
    seq = [evidence_confidence(n) for n in range(1, 21)]
    assert all(a <= b for a, b in zip(seq, seq[1:]))
    assert seq[4] == 0.96875 and seq[-1] == 0.9999
