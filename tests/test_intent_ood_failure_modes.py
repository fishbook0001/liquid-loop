"""OOD 失效模式回归锁定（docs/intent_audit/ood_failure_modes.md 配套）。

本文件只锁定**现状与已接守卫**，不新增改变生产派发决策的护栏：

- FM-01～FM-05：原型路径在审计 26 句上的可复现 top1 选择（字面碎片误吸现状）；
  低置信 / margin 兜底已由 `test_intent_plan.py` 的澄清测试覆盖，这里只锁标签选择与概率分布形状。
- FM-06：保形空集合 / 多候选 → ask； oversized 集合的 raw=reject 在规划层降级为 ask。
- FM-07：未传 qhat → status=uncalibrated，不生成集合，退回 margin / 熵兜底。
- FM-10：OOD 相似度阈值保持 0.0，分支记录分数但不触发澄清。

硬边界：不加载 / 改写 `live/head.npz`，不重训头，不调高 OOD 阈值；头路径塌缩与
reset 零样本（FM-08 / FM-09）属离线实验路径，仅在本文档登记，不在此断言头输出。

可选依赖：原型分类需要 bge matcher（torch / transformers）；缺失时整组原型
用例跳过，不阻断其余测试收集（与 `test_intent_gate.py` 的守卫口径一致）。
"""

from __future__ import annotations

import pytest

from liquid_loop.intent.semantic import semantic_available
from liquid_loop_orchestrator import intent_plan
from liquid_loop_orchestrator.intent_plan import (
    OOD_MIN_SIMILARITY,
    _conformal_decision,
)

_AVAILABLE, _REASON = semantic_available()
pytestmark = pytest.mark.skipif(not _AVAILABLE, reason=_REASON)


# ── FM-01～FM-05：原型选择现状（审计 §4.1 七条，当前基线逐条复核一致）─────────
# 只断言 top1 标签与概率基本性质；不断言「正确标签」——误吸是已登记的现状风险。

_PROTOTYPE_CASES = [
    # (text, 现状 top1, 依据见 ood_failure_modes.md)
    ("落地", "confirm"),                          # FM-01：confirm 原型「批准落+蒸」含「落」
    ("嗯", "reset"),                              # FM-01：近均匀分布，短句无句法
    ("帮我看看这个报错", "source"),               # FM-02：source 原型「这个链接你看一下」误吸
    ("收到，就这么办", "continue"),               # FM-03：confirm 原型只覆盖短词
    ("这个方案我不太认同 换个思路", "discuss"),  # FM-04：correct 原型只覆盖「不是…是…」
    ("全部按你说的来", "execute"),                # FM-05：execute 原型吸「全部」碎片
    ("能跑吗", "discuss"),                        # FM-05：discuss 原型抢 query 的「能不能」
]


@pytest.mark.parametrize("text,expected_top", _PROTOTYPE_CASES, ids=lambda c: c[0][:12])
def test_prototype_top1_matches_audit_baseline(text: str, expected_top: str):
    from liquid_loop.intent import userintent

    probs = userintent.classify(text)
    top = max(probs, key=lambda k: probs[k])
    assert top == expected_top
    # 概率分布形状：和为 1，十类齐全，top1 概率在 (0, 1) 内
    assert abs(sum(probs.values()) - 1.0) < 1e-9
    assert set(probs) == {u.value for u in userintent.UserIntent}
    assert 0.0 < probs[top] < 1.0


def test_prototype_classification_is_deterministic():
    """同一语句两次分类结果一致；原型向量缓存不得在调用间漂移。"""
    from liquid_loop.intent import userintent

    first = userintent.classify("落地")
    second = userintent.classify("落地")
    assert first == second


def test_prototype_similarity_keys_match_class_labels():
    """相似度字典与概率字典标签集合一致；供 OOD 分数记录使用。"""
    from liquid_loop.intent import userintent

    probs = userintent.classify("帮我看看这个报错")
    sims = userintent.prototype_similarity("帮我看看这个报错")
    assert set(sims) == set(probs)
    assert all(isinstance(v, float) for v in sims.values())


def test_plan_records_prototype_label_and_clarifies_on_low_confidence():
    """原型误吸标签被如实记录；低置信（<0.5）走澄清兜底，不自动派发。

    这是规划层现有守卫的现状锁定，不是对标签正确性的背书。
    """
    plan = intent_plan.plan("帮我看看这个报错", cards=[], agent_id="doubao")
    assert plan.label == "source"
    assert plan.confidence < intent_plan.CLARIFY_CONFIDENCE
    assert plan.needs_clarification is True
    assert plan.fallback == "clarify"


# ── FM-06：保形集合动作口径（空集 / 多候选 → ask；reject 降级 ask）────────────

def test_conformal_empty_set_is_ask_not_reject():
    """FM-06 现状：空集合 → ask（审计旧运行的 reject 口径已在规划层替换）。"""
    probs = {"query": 0.4, "discuss": 0.35, "meta": 0.25}
    result = _conformal_decision(probs, qhat=0.1)  # qhat 很低 → 各类均被排除 → 空集
    assert result["status"] == "calibrated"
    assert result["set"] == []
    assert result["decision"] == "ask"
    assert result["raw"] == "ask"


def test_conformal_multi_candidate_set_is_ask():
    probs = {"execute": 0.52, "continue": 0.40, "query": 0.08}
    result = _conformal_decision(probs, qhat=0.95)
    assert result["status"] == "calibrated"
    assert len(result["set"]) >= 2
    assert result["decision"] == "ask"


def test_conformal_single_candidate_is_act():
    probs = {"execute": 0.85, "continue": 0.10, "query": 0.05}
    result = _conformal_decision(probs, qhat=0.5)
    assert result["set"] == ["execute"]
    assert result["decision"] == "act"
    assert result["raw"] == "act"


def test_conformal_oversized_set_reject_is_downgraded_to_ask(monkeypatch):
    """FM-06 守卫：`decide` 的 reject（集合过大）在规划层降级为 ask，不静默硬拒识。"""
    from liquid_loop.intent import conformal

    monkeypatch.setattr(
        conformal,
        "predict_set",
        lambda probs, qhat, adaptive=False: tuple(f"c{i}" for i in range(10)),
    )
    probs = {f"c{i}": 0.1 for i in range(10)}
    result = _conformal_decision(probs, qhat=0.5)
    assert result["raw"] == "reject"
    assert result["decision"] == "ask"


# ── FM-07：未传 qhat → uncalibrated，退回 margin / 熵兜底 ──────────────────────

def test_conformal_without_qhat_is_uncalibrated():
    """FM-07 现状：无校准集时不生成集合、不做保形裁定。"""
    probs = {"execute": 0.85, "continue": 0.10, "query": 0.05}
    result = _conformal_decision(probs, qhat=None)
    assert result == {"status": "uncalibrated"}


def test_plan_uncalibrated_records_status_without_set(monkeypatch):
    """规划层：qhat 缺省时 conformal 上下文为 uncalibrated，不含 set / decision。"""
    probs = {"execute": 0.85, "continue": 0.10, "query": 0.05}
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("execute", 0.85, probs),
    )
    plan = intent_plan.plan("调研论文并汇总", cards=[], agent_id="doubao")
    conformal_ctx = plan.context["conformal"]
    assert conformal_ctx["status"] == "uncalibrated"
    assert "set" not in conformal_ctx
    assert "decision" not in conformal_ctx


# ── FM-10：OOD 相似度阈值现状（0.0，分支记录分数但不触发）─────────────────────

def test_ood_threshold_remains_dormant_zero():
    """FM-10 现状：阈值无校准样本前保持 0.0；本测试不调高它。"""
    assert OOD_MIN_SIMILARITY == 0.0


def test_plan_ood_scores_recorded_but_threshold_does_not_trigger(monkeypatch):
    """相似度分数写入上下文；max_sim < 0.0 不成立，不追加 ood_similarity 澄清理由。"""
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("execute", 0.9, {"execute": 0.9}),
    )
    monkeypatch.setattr(
        "liquid_loop.intent.userintent.prototype_similarity",
        lambda text, matcher=None: {"execute": 0.2, "query": 0.15},
    )
    plan = intent_plan.plan("完全不在意图池内的一句话", matcher=object(), agent_id="doubao")
    ood = plan.context["ood"]
    assert ood["top_label"] == "execute"
    assert ood["max_similarity"] == pytest.approx(0.2)
    # 阈值 0.0：0.2 < 0.0 为 False；理由列表不得含 ood_similarity
    assert all("ood_similarity" not in reason for reason in plan.rationale)


def test_plan_ood_block_empty_when_matcher_absent():
    """matcher 缺失时不计算相似度，ood 上下文为空字典（不报错、不猜分数）。"""
    plan = intent_plan.plan("现在什么进度", cards=[], agent_id="doubao")
    assert plan.context["ood"] == {}
