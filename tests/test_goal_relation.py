"""GoalTracker 长程目标关系判定：延续 / 强化 / 冲突 / 新目标。

规则只做词面与状态匹配，不加载向量模型、不训练、不写记忆；判定原因全部留痕。
"""
from pathlib import Path

from liquid_loop.session import (
    GoalTracker,
    classify_goal_relation,
    goal_history_from_workspace,
)


def test_continuation_reuses_active_goal():
    existing = "推进液环记忆治理与规则收口"
    current = "继续完成液环记忆治理收口"
    out = classify_goal_relation(current, existing)

    assert out["relation"] == "continuation"
    assert out["score"] > 0.2
    assert "continue_marker" in out["reason"]
    assert out["scale"] == "step"


def test_strengthen_adds_constraint_to_same_goal():
    existing = "液环记忆治理与规则维护"
    current = "另外补充液环记忆稳定性规则"
    out = classify_goal_relation(current, existing)

    assert out["relation"] == "strengthen"
    assert out["score"] > 0.2
    assert "strengthen_marker" in out["reason"]


def test_conflict_marker_on_matched_goal():
    existing = "推进液环记忆治理与规则落地"
    current = "停止并取消液环记忆治理方向"
    out = classify_goal_relation(current, existing)

    assert out["relation"] == "conflict"
    assert out["score"] > 0.2
    assert "conflict_marker" in out["reason"]


def test_low_overlap_is_new_goal():
    existing = "液环记忆治理与规则收口"
    current = "调试电动车充电器与线路故障"
    out = classify_goal_relation(current, existing)

    assert out["relation"] == "new_goal"
    assert out["score"] == 0.0
    assert "low_overlap" in out["reason"]


def test_missing_existing_goal_is_new_goal():
    out = classify_goal_relation("推进军师调研报告", None)

    assert out["relation"] == "new_goal"
    assert out["goal_id"] == ""
    assert "no_active_goal" in out["reason"]


def test_tracker_relate_ignores_terminal_session_goal(tmp_path: Path):
    tracker = GoalTracker(root=tmp_path)
    tracker.create("g1", "液环记忆治理与规则维护", session_id="s1")
    tracker.transition("g1", "active")
    tracker.complete("g1")

    out = tracker.relate("s1", "继续推进液环记忆治理收口")

    assert out["relation"] == "new_goal"
    assert out["goal_id"] == ""


def test_tracker_relate_binds_session_goal(tmp_path: Path):
    tracker = GoalTracker(root=tmp_path)
    tracker.create("g1", "液环记忆治理与规则维护", session_id="s1")
    tracker.transition("g1", "active")

    out = tracker.relate("s1", "另外补充液环记忆稳定性规则")

    assert out["goal_id"] == "g1"
    assert out["relation"] == "strengthen"
    assert out["session_id"] == "s1"


def test_history_expands_existing_context_and_records_refs():
    existing = "电动车充电器与线路故障"
    current = "液环记忆治理规则"
    history = [{"id": "h1", "content": "液环记忆治理规则"}]

    out = classify_goal_relation(current, existing, history=history)

    assert out["history_count"] == 1
    assert out["history_refs"] == ["h1"]
    assert out["score"] > 0.2
    assert out["relation"] == "continuation"


def test_tracker_relate_accepts_history(tmp_path: Path):
    tracker = GoalTracker(root=tmp_path)
    tracker.create("g1", "液环记忆治理与规则维护", session_id="s1")
    tracker.transition("g1", "active")
    history = [{"id": "h1", "content": "液环记忆补充规则"}]

    out = tracker.relate("s1", "另外补充液环记忆稳定性规则", history=history)

    assert out["goal_id"] == "g1"
    assert out["history_refs"] == ["h1"]


class _FakeEvidence:
    def __init__(self, id: str, content: str) -> None:
        self.id = id
        self.agent_id = "*"
        self.content = content
        self.anchor_id = "a1"
        self.timestamp = "2026-12-14T10:00:00"
        self.confidence = 0.9
        self.invalidated_at = ""
        self.archived = False
        self.superseded_by = ""


class _FakeMemory:
    def __init__(self, id: str, content: str) -> None:
        self.id = id
        self.content = content
        self.scope = "consensus"
        self.contributors = ["*"]
        self.formed_at = "2026-12-14T10:00:00"
        self.evidence_ids = []
        self.superseded_by = ""
        self.invalidated_at = ""


class _FakeState:
    def __init__(self, evidences: list[_FakeEvidence], memories: list[_FakeMemory]) -> None:
        self.evidences = evidences
        self.memories = memories
        self.anchors = []
        self.updated_at = "2026-12-14T10:00:00"


def test_workspace_history_uses_rar_visible_candidates():
    state = _FakeState(
        [_FakeEvidence("e1", "液环记忆治理规则")],
        [_FakeMemory("m1", "无关的任务清单")],
    )

    history = goal_history_from_workspace(state, "液环记忆治理", agent_id="*", top_k=5)

    assert [item["id"] for item in history] == ["e1"]
    assert history[0]["type"] == "evidence"
    assert history[0]["content"] == "液环记忆治理规则"


def test_workspace_history_empty_without_state_or_query():
    assert goal_history_from_workspace(None, "查询") == []
    assert goal_history_from_workspace(_FakeState([], []), "") == []
