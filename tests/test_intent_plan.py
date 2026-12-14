"""N8 intent_plan 规划器测试：策略映射 / 出价 / 授权定级 / 契约生成。

分类器本体的效果由 intent 包测试覆盖；这里只测 L1 适配层的确定性策略逻辑。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from liquid_loop_orchestrator.intent_plan import CLARIFY_CONFIDENCE, CLARIFY_MARGIN, plan
from liquid_loop_orchestrator import card_schema
from liquid_loop_orchestrator.contract import validate_contract
from liquid_loop_orchestrator.orchestrator import OrchestratorCore
from liquid_loop.intent.context import Context, Turn
from liquid_loop.intent import conformal
from liquid_loop.identity import MissingAgentId


def _cards() -> list[dict]:
    return [
        {"agent_id": "doubao", "capabilities": ["junshi-research 主力蒸馏"], "trust_level": 2},
        {"agent_id": "vera", "capabilities": ["code-maintenance 代码审计"], "trust_level": 2},
    ]


def _patch_classifier(monkeypatch, label: str, conf: float) -> None:
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: (label, conf, {label: conf}),
    )


def _plan(text: str, **kwargs):
    kwargs.setdefault("agent_id", "doubao")
    return plan(text, **kwargs)


def test_plan_rejects_missing_or_reserved_agent_id(monkeypatch):
    _patch_classifier(monkeypatch, "query", 0.9)
    with pytest.raises(MissingAgentId):
        plan("现在什么进度", cards=[])
    for bad in ("", "   ", "anonymous", "unknown", "system", "default"):
        with pytest.raises(MissingAgentId):
            plan("现在什么进度", cards=[], agent_id=bad)


def test_plan_carries_valid_caller_agent_id(monkeypatch):
    _patch_classifier(monkeypatch, "query", 0.9)
    p = plan("现在什么进度", cards=[], agent_id="vera")

    assert p.agent_id == "vera"
    assert p.context["agent_id"] == "vera"
    assert p.contract.metadata["agent_id"] == "vera"
    assert validate_contract(p.contract).ok


def test_query_policy_read_main_direct(monkeypatch):
    _patch_classifier(monkeypatch, "query", 0.9)
    p = _plan("现在什么进度", cards=_cards())
    assert p.auth_level == "read"
    assert p.fallback == "main_direct"
    assert p.needs_clarification is False
    assert p.contract.metadata["auth_level"] == "read"
    assert validate_contract(p.contract).ok


def test_research_delegate_bid_winner(monkeypatch):
    _patch_classifier(monkeypatch, "execute", 0.8)
    p = _plan("调研这份 arxiv 论文", cards=_cards())
    assert p.capability == "junshi-research"
    assert p.auth_level == "local-write"
    assert len(p.bids) == 1
    assert p.route is not None and p.route.winner == "doubao"
    assert p.fallback == "delegate"
    assert validate_contract(p.contract).ok


def test_reset_irreversible_clarify(monkeypatch):
    _patch_classifier(monkeypatch, "reset", 0.9)
    p = _plan("算了，删除这条记忆", cards=_cards())
    assert p.auth_level == "irreversible"
    assert p.needs_clarification
    assert p.fallback == "clarify"
    assert p.contract.stop  # 副作用关键词必须显式声明停止条件
    assert validate_contract(p.contract).ok


def test_external_clarify(monkeypatch):
    _patch_classifier(monkeypatch, "execute", 0.8)
    p = _plan("把报告推送到外部群", cards=[])
    assert p.auth_level == "external"
    assert p.needs_clarification and p.fallback == "clarify"
    assert validate_contract(p.contract).ok


def test_contract_metadata_and_boundaries(monkeypatch):
    _patch_classifier(monkeypatch, "query", 0.9)
    p = _plan("进度如何", cards=[])
    c = p.contract
    assert c.metadata["required_capability"] == p.capability
    assert c.metadata["intent_label"] == "query"
    assert c.boundary_kind == ["capability"] * len(c.boundaries)
    assert c.goal == "进度如何"


def test_unmatched_card_excluded_from_bids(monkeypatch):
    _patch_classifier(monkeypatch, "execute", 0.8)
    p = _plan("调研论文", cards=_cards())
    agent_ids = [b.agent_id for b in p.bids]
    assert agent_ids == ["doubao"]


def test_real_classifier_smoke():
    p = _plan("继续", cards=[])
    assert isinstance(p.probs, dict)
    assert p.fallback in ("main_direct", "clarify", "delegate")
    assert p.contract is not None


def test_route_mode_marks_evidence_request(monkeypatch):
    _patch_classifier(monkeypatch, "source", 0.9)
    p = _plan("这个链接怎么处理", cards=[])
    assert p.context["route_mode"] == "evidence"


def test_route_mode_marks_action_request(monkeypatch):
    _patch_classifier(monkeypatch, "execute", 0.9)
    p = _plan("全量执行", cards=[])
    assert p.context["route_mode"] == "action"


def test_route_mode_marks_governance_request(monkeypatch):
    _patch_classifier(monkeypatch, "correct", 0.9)
    p = _plan("修正：不要动策略表", cards=[])
    assert p.context["route_mode"] == "governance"


def test_plan_records_causal_anchor_snapshot_when_state_provided(monkeypatch):
    _patch_classifier(monkeypatch, "execute", 0.9)
    active = SimpleNamespace(
        id="e1", archived=False, superseded_by="", invalidated_at="",
        evolve_status="", causal={"caused_by": ["a1"]},
    )
    stale = SimpleNamespace(
        id="e2", archived=True, superseded_by="", invalidated_at="",
        evolve_status="", causal={},
    )
    anchor = SimpleNamespace(id="a1", causal={"enables": ["e1"]})
    relation = SimpleNamespace(
        source_id="a1", target_id="e1", relation_type="depends_on", weight=0.8,
    )
    state = SimpleNamespace(
        anchors=[anchor], evidences=[active, stale], memories=[],
        relations=[relation], unresolved_ids=[],
    )
    p = _plan("调研论文并核对前提", cards=[], state=state)
    anchors = p.context["causal_anchors"]
    assert anchors["available"] is True
    assert anchors["premises"]["retained"] == 1
    assert anchors["premises"]["excluded"] == [{"memory_id": "e2", "reason": "archived"}]
    assert anchors["relation_types"] == {"depends_on": 1}
    assert anchors["causal_edge_types"] == {"caused_by": 1, "enables": 1}
    assert anchors["relations"] == [{
        "source_id": "a1", "target_id": "e1",
        "relation_type": "depends_on", "weight": 0.8,
    }]


def test_plan_records_empty_causal_anchor_snapshot_without_state(monkeypatch):
    _patch_classifier(monkeypatch, "query", 0.9)
    p = _plan("现在什么进度", cards=[])
    anchors = p.context["causal_anchors"]
    assert anchors["available"] is False
    assert anchors["premises"] == {"retained": 0, "excluded": []}
    assert anchors["conflicts"] == []


def test_plan_snapshot_registers_real_workspace_conflicts_read_only(monkeypatch):
    from liquid_loop.workspace_state import WorkspaceState
    from liquid_loop.workspace_models import Anchor, Evidence, AnchorRelation, Conflict

    _patch_classifier(monkeypatch, "query", 0.9)
    state = WorkspaceState()
    anchor = Anchor(name="锚点", causal={"enables": ["e1"]})
    evidence = Evidence(content="证据", archived=False, causal={"caused_by": [anchor.id]})
    relation = AnchorRelation(source_id=anchor.id, target_id=evidence.id, relation_type="depends_on", weight=0.8)
    conflict = Conflict(anchor_a=anchor.id, anchor_b=evidence.id, description="口径冲突")
    state.anchors.append(anchor)
    state.evidences.append(evidence)
    state.relations.append(relation)
    state.conflicts.append(conflict)

    p = _plan("调研论文并核对前提", cards=[], state=state)
    anchors = p.context["causal_anchors"]
    assert anchors["available"] is True
    assert anchors["premises"]["retained"] == 1
    assert anchors["conflicts"] == [
        {"anchor_a": anchor.id, "anchor_b": evidence.id, "description": "口径冲突"}
    ]
    # 冲突只登记为审计簿记：不进入候选概率、授权或派发裁定。
    assert "conflict_score" not in p.context
    assert p.auth_level == "read"
    assert anchors["relation_types"] == {"depends_on": 1}
    assert anchors["causal_edge_types"] == {"enables": 1, "caused_by": 1}
    assert len(anchors["relations"]) == 1


def _pending_context(task: str) -> Context:
    ctx = Context()
    ctx.pending = [task]
    return ctx


def test_continue_phrase_binds_to_pending_task():
    ctx = _pending_context("调研 E5-Mistral 论文并生成报告")
    p = _plan("继续", cards=[], context=ctx)
    assert p.label == "continue"
    assert p.confidence >= CLARIFY_CONFIDENCE
    assert p.capability == "junshi-research"
    assert p.contract.inputs == ["上文任务：调研 E5-Mistral 论文并生成报告"]
    assert p.contract.metadata["context_target"] == "调研 E5-Mistral 论文并生成报告"


def test_expand_phrase_uses_pending_context():
    ctx = _pending_context("完善意图识别上下文匹配规则")
    p = _plan("补充", cards=[], context=ctx)
    assert p.label == "expand"
    assert p.contract.metadata["context_target"] == "完善意图识别上下文匹配规则"


def test_confirm_phrase_binds_to_pending_approval():
    ctx = _pending_context("批准落+蒸并写入台账")
    p = _plan("好", cards=[], context=ctx)
    assert p.label == "confirm"
    assert p.auth_level == "read"


def test_continue_does_not_inherit_pending_delete_authorization():
    ctx = _pending_context("删除旧的实验记忆并清理台账")
    p = _plan("继续", cards=[], context=ctx)
    assert p.label == "continue"
    assert p.auth_level != "irreversible"
    assert p.contract.metadata["context_target"] == "删除旧的实验记忆并清理台账"


def test_missing_task_object_marks_clarify_without_inventing_target(monkeypatch):
    _patch_classifier(monkeypatch, "execute", 0.9)
    p = _plan("帮我处理下", cards=[])

    assert p.needs_clarification
    assert p.fallback == "clarify"
    assert any("missing_task_object" in reason for reason in p.rationale)
    assert p.context["missing_task_object"] is True
    assert p.contract.metadata["missing_task_object"] is True
    assert p.contract.inputs == ["缺少处理对象：当前语句与 pending 均未声明任务对象"]
    assert p.contract.goal == "帮我处理下"
    assert validate_contract(p.contract).ok


def test_missing_task_object_not_marked_when_pending_target_exists(monkeypatch):
    ctx = _pending_context("调研 E5-Mistral 论文并生成报告")
    _patch_classifier(monkeypatch, "continue", 0.9)
    p = _plan("帮我处理下", cards=[], context=ctx)

    assert p.context.get("missing_task_object") is False
    assert not any("missing_task_object" in reason for reason in p.rationale)
    assert p.contract.metadata["context_target"] == "调研 E5-Mistral 论文并生成报告"


def test_confirm_does_not_inherit_pending_external_authorization():
    ctx = _pending_context("把报告推送到外部群并发布")
    p = _plan("好", cards=[], context=ctx)
    assert p.label == "confirm"
    assert p.auth_level != "external"


def test_delete_synonym_requires_confirmation():
    p = _plan("删掉旧的实验记忆", cards=[])
    assert p.auth_level == "irreversible"
    assert p.needs_clarification and p.contract.stop
    assert validate_contract(p.contract).ok


def test_enqueue_plan_delegate_routes(monkeypatch):
    _patch_classifier(monkeypatch, "execute", 0.8)
    p = _plan("调研论文", cards=_cards())
    oc = OrchestratorCore()
    t = oc.enqueue_plan(p)
    assert t.status == "pending"
    assert t.decision["intent"]["winner"] == "doubao"
    assert t.decision["intent"]["agent_id"] == "doubao"
    oc.dispatch(t.task_id)
    done = oc.get(t.task_id)
    assert done.status == "assigned"
    assert done.assignee == "doubao"


def test_enqueue_plan_clarify_holds_before_confirm(monkeypatch):
    _patch_classifier(monkeypatch, "reset", 0.9)
    p = _plan("删除旧记忆", cards=[])
    oc = OrchestratorCore()
    t = oc.enqueue_plan(p)
    assert t.status == "awaiting_confirm"
    assert t.decision["intent"]["blocked"] == "clarify_before_dispatch"


def test_low_margin_triggers_clarify(monkeypatch):
    probs = {"execute": 0.52, "continue": 0.45, "query": 0.03}
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("execute", 0.52, probs),
    )
    p = _plan("调研论文并补充结论", cards=[])
    assert p.needs_clarification
    assert p.fallback == "clarify"
    assert p.context["ambiguity"]["margin"] < CLARIFY_MARGIN


def test_high_entropy_triggers_clarify(monkeypatch):
    probs = {"execute": 0.52, "continue": 0.30, "query": 0.18}
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("execute", 0.52, probs),
    )
    p = _plan("记录这次教训并继续推进", cards=[])
    assert p.needs_clarification
    assert p.fallback == "clarify"
    assert p.context["ambiguity"]["entropy"] >= 0.80


def test_high_confidence_clear_second_keeps_direct(monkeypatch):
    probs = {"execute": 0.85, "continue": 0.10, "query": 0.05}
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("execute", 0.85, probs),
    )
    p = _plan("调研论文并汇总", cards=[])
    assert p.needs_clarification is False
    assert p.fallback == "main_direct"
    assert p.context["ambiguity"]["margin"] >= CLARIFY_MARGIN


def test_conformal_single_set_keeps_direct(monkeypatch):
    """CICC 口径：预测集合单候选 + 清晰概率分布 → 不被 conformal 触发澄清。"""
    probs = {"execute": 0.85, "continue": 0.10, "query": 0.05}
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("execute", 0.85, probs),
    )
    monkeypatch.setattr(conformal, "predict_set", lambda p, qhat, adaptive=False: ("execute",))
    p = _plan("调研论文并汇总", cards=[], qhat=0.5)
    assert p.context["conformal"]["set"] == ["execute"]
    assert p.context["conformal"]["decision"] == "act"
    assert p.context["ambiguity"]["margin"] >= CLARIFY_MARGIN
    assert p.needs_clarification is False
    assert p.fallback == "main_direct"


def test_conformal_multi_set_triggers_clarify(monkeypatch):
    """集合 2..max_ask → ask（澄清），不静默 reject。"""
    probs = {"execute": 0.52, "continue": 0.40, "query": 0.08}
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("execute", 0.52, probs),
    )
    monkeypatch.setattr(
        conformal, "predict_set", lambda p, qhat, adaptive=False: ("execute", "continue")
    )
    p = _plan("调研论文并补充结论", cards=[], qhat=0.5)
    assert p.context["conformal"]["decision"] == "ask"
    assert p.needs_clarification
    assert p.fallback == "clarify"


def test_conformal_empty_set_clarifies_not_reject(monkeypatch):
    """空集合 → ask；规划层不使用 conformal 的 reject 硬拒识。"""
    probs = {"query": 0.4, "discuss": 0.35, "meta": 0.25}
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("query", 0.4, probs),
    )
    monkeypatch.setattr(conformal, "predict_set", lambda p, qhat, adaptive=False: ())
    p = _plan("这个方案要不要再对齐", cards=[], qhat=0.5)
    assert p.context["conformal"]["decision"] == "ask"
    assert p.needs_clarification
    assert p.fallback == "clarify"


def test_conformal_no_qhat_records_uncalibrated(monkeypatch):
    """未传 qhat（无校准集）→ 不生成集合，标记 uncalibrated，退回 margin/熵兜底。"""
    probs = {"execute": 0.85, "continue": 0.10, "query": 0.05}
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("execute", 0.85, probs),
    )
    p = _plan("调研论文并汇总", cards=[])
    assert p.context["conformal"]["status"] == "uncalibrated"
    assert "set" not in p.context["conformal"]
    assert p.needs_clarification is False


def test_clause_split_rule_only_no_rewrite():
    """多意图拆分：规则切并列从句，保留原文片段，不生成改写。"""
    from liquid_loop_orchestrator.intent_plan import _split_clauses
    clauses = _split_clauses("调研论文并补充结论，另外核对证据锚点")
    assert clauses == ["调研论文并补充结论", "核对证据锚点"]
    assert _split_clauses("继续") == ["继续"]


def test_plan_records_clause_candidates(monkeypatch):
    """并列从句候选写入上下文；不改变单标签裁定与派发。"""
    probs = {"source": 0.6, "expand": 0.3, "query": 0.1}
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("source", 0.6, probs),
    )
    p = _plan("复制打开抖音链接，另外调研长期记忆机制", cards=[])
    assert p.context["clauses"] == ["复制打开抖音链接", "调研长期记忆机制"]


def test_clause_split_remains_text_only_without_labels(monkeypatch):
    """P3 收口：从句级标签仲裁仍冻结在人工边界口径后，代码不补从句标签。"""
    probs = {"source": 0.6, "expand": 0.3, "query": 0.1}
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("source", 0.6, probs),
    )
    p = _plan("复制打开抖音链接，另外调研长期记忆机制", cards=[])

    assert p.context["clauses"] == ["复制打开抖音链接", "调研长期记忆机制"]
    assert "clause_labels" not in p.context
    assert p.label == "source"


def test_invalid_card_schema_excluded_from_bids(monkeypatch):
    _patch_classifier(monkeypatch, "execute", 0.8)
    cards = [
        {"agent_id": "valid", "capabilities": ["junshi-research 主力蒸馏"], "trust_level": 2},
        {"agent_id": "bad", "capabilities": "not-list", "trust_level": 2},
    ]
    p = _plan("调研论文", cards=cards)

    assert [bid.agent_id for bid in p.bids] == ["valid"]
    assert p.bids[0].metadata["eligible_actions"] == []
    assert card_schema.validate_card_schema(cards[1]).ok is False


def test_plan_default_acceptance_required(monkeypatch):
    _patch_classifier(monkeypatch, "query", 0.9)
    p_read = _plan("现在什么进度", cards=[])
    assert p_read.contract.acceptance == ["truthy"]
    _patch_classifier(monkeypatch, "execute", 0.8)
    p_write = _plan("调研论文并汇总", cards=[])
    assert "truthy" in p_write.contract.acceptance
    assert "length>=10" in p_write.contract.acceptance


def test_complete_keeps_prior_failed(monkeypatch):
    _patch_classifier(monkeypatch, "execute", 0.8)
    p = _plan("调研论文", cards=[])  # 无卡片 → 空出价
    oc = OrchestratorCore()
    t = oc.enqueue_plan(p)
    oc.dispatch(t.task_id)
    assert oc.get(t.task_id).status == "failed"
    oc.complete(t.task_id, "任意结果")
    assert oc.get(t.task_id).status == "failed"
    assert oc.get(t.task_id).decision["acceptance"]["blocked"] == "prior_failed"


def test_complete_refuses_done_without_acceptance(monkeypatch):
    _patch_classifier(monkeypatch, "query", 0.9)
    p = _plan("进度如何", cards=[])
    p.contract.acceptance = []  # 模拟契约被清空
    oc = OrchestratorCore()
    t = oc.enqueue_plan(p)
    oc.complete(t.task_id, "结果")
    assert oc.get(t.task_id).status == "failed"
    assert oc.get(t.task_id).decision["acceptance"]["blocked"] == "acceptance_missing"


def test_ood_low_similarity_triggers_clarify(monkeypatch):
    _patch_classifier(monkeypatch, "execute", 0.9)
    monkeypatch.setattr("liquid_loop_orchestrator.intent_plan.OOD_MIN_SIMILARITY", 0.9)
    monkeypatch.setattr(
        "liquid_loop.intent.userintent.prototype_similarity",
        lambda text, matcher=None: {"execute": 0.2, "query": 0.15},
    )
    p = _plan("完全不在意图池内的一句话", matcher=object())
    assert p.needs_clarification is True
    assert "ood_similarity" in p.rationale[-1]
    assert p.context["ood"]["max_similarity"] == pytest.approx(0.2)
    assert p.context["ood"]["top_label"] == "execute"


def test_ood_empty_when_matcher_absent(monkeypatch):
    _patch_classifier(monkeypatch, "query", 0.9)
    p = _plan("现在什么进度")
    assert p.context["ood"] == {}


def test_plan_builds_structured_intent_candidates_without_routing_change(monkeypatch):
    probs = {"execute": 0.72, "query": 0.18, "continue": 0.10}
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("execute", 0.72, probs),
    )
    active = SimpleNamespace(
        id="e1", archived=False, superseded_by="", invalidated_at="",
        evolve_status="", causal={"caused_by": ["a1"]},
    )
    stale = SimpleNamespace(
        id="e2", archived=True, superseded_by="", invalidated_at="",
        evolve_status="", causal={},
    )
    state = SimpleNamespace(anchors=[], evidences=[active, stale], memories=[],
                            relations=[], unresolved_ids=[])
    p = _plan("调研论文并补充结论", cards=[], state=state)

    candidates = p.context["intent_candidates"]
    assert [c["label"] for c in candidates] == ["execute", "query", "continue"]
    top = candidates[0]
    assert top["action"] == "action"
    assert top["auth_level"] == "local-write"
    assert top["delegate_ok"] is True
    assert top["source"] == "planner_policy"
    assert top["evidence"]["probability"] == pytest.approx(0.72)

    premise = next(item for item in top["prerequisites"] if item["name"] == "premise")
    assert premise["satisfied"] is False
    assert premise["retained"] == 1
    assert premise["excluded"] == [{"memory_id": "e2", "reason": "archived"}]

    assert p.label == "execute"
    assert p.auth_level == "local-write"
    assert p.contract.metadata["intent_candidate_count"] == 3
    assert p.contract.metadata["top_intent_candidate"] == "execute"


def test_plan_records_resolved_references_without_promoting_weak_binding(monkeypatch):
    _patch_classifier(monkeypatch, "query", 0.9)
    ctx = Context()
    ctx.add(Turn(role="user", text="E5 论文调研", act="source", entities=("E5",), done=True))

    p = _plan("这个怎么处理", cards=[], context=ctx)
    refs = p.context["resolved_references"]
    assert refs
    assert refs[0]["marker"] == "这个"
    assert refs[0]["target"] == "E5"
    assert refs[0]["weak"] is True
    assert p.contract.metadata["resolved_reference_count"] == 1


def test_plan_keeps_feedback_isolated_from_training_fields(monkeypatch):
    _patch_classifier(monkeypatch, "query", 0.9)
    feedback = {"kind": "reject", "rejected_label": "continue", "note": "上一轮不是继续"}

    p = _plan("现在什么进度", cards=[], feedback=feedback)

    recorded = p.context["feedback"]
    assert recorded["kind"] == "reject"
    assert recorded["rejected_label"] == "continue"
    assert recorded["external_sample"] is False
    assert recorded["train_eligible"] is False
    assert p.contract.metadata["feedback"] == recorded


def test_intent_candidates_record_blocked_prerequisites_without_routing_change(monkeypatch):
    probs = {"execute": 0.72, "query": 0.18, "continue": 0.10}
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("execute", 0.72, probs),
    )
    p = _plan("帮我处理下", cards=[])

    candidates = p.context["intent_candidates"]
    top = candidates[0]
    assert top["blocked"] is True
    assert top["blockers"] == ["task_object"]
    assert p.label == "execute"
    assert p.auth_level == "local-write"
    assert p.needs_clarification is True
    assert p.fallback == "clarify"


def test_principle_layers_record_goal_context_boundary_evidence_feedback(monkeypatch):
    _patch_classifier(monkeypatch, "reset", 0.9)
    feedback = {"kind": "correct", "rejected_label": "continue", "note": "方向已纠正"}
    relation = {"relation": "conflict", "goal_id": "g1", "score": 0.31}

    p = _plan("停止并取消旧方向", cards=[], feedback=feedback, goal_relation=relation)
    layers = p.context["principle_layers"]

    assert layers["goal"] == {"relation": "conflict", "goal_id": "g1", "attached": False}
    assert layers["context"]["missing_task_object"] is False
    assert layers["boundary"] == {"restricted_auth": True, "human_confirmation_required": True}
    assert layers["evidence"]["available"] is False
    assert layers["feedback"] == {
        "recorded": True,
        "kind": "correct",
        "train_eligible": False,
        "external_sample": False,
    }
    assert p.fallback == "clarify"


def test_plan_arbitrates_continuation_goal_as_attached(monkeypatch):
    _patch_classifier(monkeypatch, "continue", 0.9)
    relation = {"relation": "continuation", "goal_id": "g1", "score": 0.72}

    p = _plan("继续", cards=[], goal_relation=relation)

    arbitration = p.context["arbitration"]
    assert arbitration["action"] == "attach_existing_goal"
    assert arbitration["attach"] is True
    assert arbitration["goal_id"] == "g1"
    assert arbitration["relation"] == "continuation"
    assert "goal_continuation" in arbitration["reasons"]
    assert p.context["goal_relation"] == relation


def test_plan_arbitrates_conflict_goal_as_blocked(monkeypatch):
    _patch_classifier(monkeypatch, "execute", 0.9)
    relation = {"relation": "conflict", "goal_id": "g1", "score": 0.31}

    p = _plan("停止并取消旧方向", cards=[], goal_relation=relation)

    arbitration = p.context["arbitration"]
    assert arbitration["action"] == "block_conflict"
    assert arbitration["attach"] is False
    assert arbitration["goal_id"] == "g1"
    assert "goal_conflict" in arbitration["reasons"]
    assert p.needs_clarification is True
    assert p.fallback == "clarify"


def test_plan_arbitrates_new_goal_without_attachment(monkeypatch):
    _patch_classifier(monkeypatch, "execute", 0.9)
    relation = {"relation": "new_goal", "goal_id": "", "score": 0.0}

    p = _plan("调试独立的充电器问题", cards=[], goal_relation=relation)

    arbitration = p.context["arbitration"]
    assert arbitration["action"] == "start_new_goal"
    assert arbitration["attach"] is False
    assert arbitration["goal_id"] == ""
    assert "goal_new_goal" in arbitration["reasons"]


def test_intent_outcome_record_keeps_offline_training_isolation(monkeypatch):
    from liquid_loop_orchestrator.intent_plan import build_intent_outcome

    _patch_classifier(monkeypatch, "query", 0.9)
    p = _plan("现在什么进度", cards=[])

    record = build_intent_outcome(p, "corrected", note="标签纠正为 query")

    assert record["record_kind"] == "intent_outcome"
    assert record["outcome"] == "corrected"
    assert record["label"] == "query"
    assert record["fallback"] == p.fallback
    assert record["route_mode"] == p.context["route_mode"]
    assert record["external_sample"] is False
    assert record["train_eligible"] is False
    assert record["offline_only"] is True

    unknown = build_intent_outcome(p, "not_a_real_status")
    assert unknown["outcome"] == "unknown"
