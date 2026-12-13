"""写入期四态裁定器：纯规则契约 + 调度器真实接活测试。

对应军师调研 junshi_doubao_20261212_01 · stale_write_adjudicator。
"""
from __future__ import annotations

from liquid_loop.workspace import WorkspaceState
from liquid_loop_orchestrator.memory_action import MemoryActionDispatcher
from liquid_loop_orchestrator.state_adjudicator import adjudicate


def test_four_states_are_closed_and_deterministic():
    keep = adjudicate(relation="support", loser_id="e1", winner_id="e2")
    stale = adjudicate(relation="support", loser_id="e1", invalidated=True)
    replace = adjudicate(relation="contradiction", loser_id="e1", winner_id="e2")
    unknown = adjudicate(relation="contradiction", loser_id="e1")

    assert (keep.decision, stale.decision, replace.decision, unknown.decision) == (
        "KEEP", "STALE", "REPLACE", "UNKNOWN",
    )
    assert keep.action_hint == "noop"
    assert stale.action_hint == "archive-historical"
    assert replace.action_hint == "supersede"
    assert unknown.unresolved is True
    assert replace.unresolved is False


def test_dispatch_replace_wires_supersede():
    state = WorkspaceState()
    anchor = state.add_anchor("adjudicator_test", description="四态裁定测试锚点")
    loser = state.add_evidence(anchor.id, "旧位置记忆", relation="support")
    winner = state.add_evidence(anchor.id, "新位置记忆", relation="support")

    dispatcher = MemoryActionDispatcher(state=state)
    result = dispatcher.dispatch(
        "adjudicate", loser_id=loser.id, winner_id=winner.id, relation="contradiction"
    )

    assert result.ok is True
    adjudication = result.result["adjudication"]
    assert adjudication["decision"] == "REPLACE"
    assert result.result["applied"]["ok"] is True
    assert loser.superseded_by == winner.id
    assert loser.id in winner.supersedes


def test_dispatch_unknown_holds_without_mutation():
    state = WorkspaceState()
    anchor = state.add_anchor("adjudicator_unknown_test", description="未决冲突测试锚点")
    loser = state.add_evidence(anchor.id, "旧说法", relation="support")

    dispatcher = MemoryActionDispatcher(state=state)
    result = dispatcher.dispatch("adjudicate", loser_id=loser.id, relation="contradiction")

    assert result.ok is True
    adjudication = result.result["adjudication"]
    assert adjudication["decision"] == "UNKNOWN"
    assert adjudication["unresolved"] is True
    assert result.result["applied"] is None
    assert loser.superseded_by == ""
