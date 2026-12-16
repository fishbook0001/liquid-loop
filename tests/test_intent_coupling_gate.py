"""上下文承接闸门：裸短语和历史锚点不得自动绑定 pending 任务。"""
from __future__ import annotations

from liquid_loop.intent.context import Context
from liquid_loop.intent.coupling_gate import evaluate_coupling_gate
from liquid_loop_orchestrator.intent_plan import plan


def _pending_context(task: str) -> Context:
    ctx = Context()
    ctx.pending = [task]
    return ctx


def test_bare_continue_phrase_without_pending_is_blocked_from_inheritance() -> None:
    gate = evaluate_coupling_gate("继续", "continue", Context())

    assert gate["allowed_to_inherit_context"] is False
    assert gate["binding_source"] == "none"
    assert gate["clarify_required"] is True
    assert gate["block_reason"] == "bare_context_phrase_without_pending"
    assert gate["anchor_basis"]["context_phrases_hit"] == ["continue"]


def test_continue_phrase_binds_only_to_pending_task() -> None:
    ctx = _pending_context("调研 ACON 论文并生成报告")
    gate = evaluate_coupling_gate("继续", "continue", ctx)

    assert gate["allowed_to_inherit_context"] is True
    assert gate["binding_source"] == "pending"
    assert gate["clarify_required"] is False
    assert gate["anchor_basis"]["pending_target"] == "调研 ACON 论文并生成报告"


def test_explicit_statement_does_not_inherit_pending_by_label_inertia() -> None:
    ctx = _pending_context("删除旧的实验记忆")
    gate = evaluate_coupling_gate("代码调试与审计脚本", "execute", ctx)

    assert gate["allowed_to_inherit_context"] is False
    assert gate["binding_source"] == "current_statement"
    assert gate["block_reason"] is None
    assert gate["anchor_basis"]["current_tokens"]


def test_context_dependent_label_without_pending_reference_requires_clarification() -> None:
    gate = evaluate_coupling_gate("把缺口分成可执行选项", "expand", Context())

    assert gate["allowed_to_inherit_context"] is False
    assert gate["clarify_required"] is True
    assert gate["block_reason"] == "context_dependent_label_without_pending_reference"


def test_plan_records_gate_and_blocks_bare_phrase_without_pending() -> None:
    p = plan("继续", cards=[], agent_id="doubao")
    gate = p.context["coupling_gate"]

    assert gate["allowed_to_inherit_context"] is False
    assert gate["clarify_required"] is True
    assert p.needs_clarification is True
    assert p.fallback == "clarify"
    assert any("context_phrase_without_pending" in reason for reason in p.rationale)


def test_plan_pending_phrase_records_pending_binding_source() -> None:
    ctx = _pending_context("完善意图识别上下文匹配规则")
    p = plan("补充", cards=[], context=ctx, agent_id="doubao")
    gate = p.context["coupling_gate"]

    assert gate["binding_source"] == "pending"
    assert gate["allowed_to_inherit_context"] is True
    assert p.contract.metadata["context_target"] == "完善意图识别上下文匹配规则"
