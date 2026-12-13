"""查询期前提拦截：纯规则状态过滤 + 调度器真实接活测试。

对应军师调研 junshi_doubao_20261212_01 · query-premise-grounding。
"""
from __future__ import annotations

from liquid_loop.workspace import WorkspaceState
from liquid_loop_orchestrator.memory_action import MemoryActionDispatcher
from liquid_loop_orchestrator.premise_guard import filter_premises


def test_premise_guard_excludes_inactive_and_unresolved():
    state = WorkspaceState()
    anchor = state.add_anchor("premise_test", description="前提拦截测试锚点")
    active = state.add_evidence(anchor.id, "活跃当前前提", agent_id="tester")
    archived = state.add_evidence(anchor.id, "已归档前提", agent_id="tester")
    archived.archived = True
    archived.superseded_by = ""
    replaced = state.add_evidence(anchor.id, "被取代前提", agent_id="tester")
    replaced.superseded_by = "winner-1"
    invalidated = state.add_evidence(anchor.id, "已失效前提", agent_id="tester")
    invalidated.invalidated_at = "2026-12-12T00:00:00+08:00"
    rejected = state.add_evidence(anchor.id, "观察期拒绝前提", agent_id="tester")
    rejected.evolve_status = "rejected"
    pending = state.add_evidence(anchor.id, "未裁定当前前提", agent_id="tester")

    result = filter_premises(
        [active, archived, replaced, invalidated, rejected, pending],
        unresolved_ids=[pending.id],
    )

    assert [item.id for item in result.retained] == [active.id]
    excluded = {item["memory_id"]: item["reason"] for item in result.excluded}
    assert excluded[archived.id] == "archived"
    assert excluded[replaced.id] == "superseded"
    assert excluded[invalidated.id] == "invalidated"
    assert excluded[rejected.id] == "rejected"
    assert excluded[pending.id] == "unresolved-current"


def test_dispatch_ground_premises_holds_unresolved():
    state = WorkspaceState()
    anchor = state.add_anchor("premise_dispatch_test", description="调度器前提拦截测试")
    active = state.add_evidence(anchor.id, "可沿用当前事实", agent_id="tester")
    pending = state.add_evidence(anchor.id, "尚未裁定事实", agent_id="tester")

    dispatcher = MemoryActionDispatcher(state=state)
    result = dispatcher.dispatch(
        "ground_premises", agent_id="tester", unresolved_ids=[pending.id]
    )

    assert result.ok is True
    retained_ids = [item["memory_id"] for item in result.result["retained"]]
    excluded = {item["memory_id"]: item["reason"] for item in result.result["excluded"]}
    assert retained_ids == [active.id]
    assert excluded[pending.id] == "unresolved-current"
    assert pending.superseded_by == ""
    assert pending.invalidated_at == ""
