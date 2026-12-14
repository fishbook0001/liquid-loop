"""编排入队把确定性目标关系记入任务决策簿记。"""
from pathlib import Path
from types import SimpleNamespace

from liquid_loop.session import GoalTracker
from liquid_loop_orchestrator.contract import TaskContract
from liquid_loop_orchestrator.orchestrator import OrchestratorCore


def test_enqueue_records_goal_relation_when_tracker_present(tmp_path: Path):
    tracker = GoalTracker(root=tmp_path)
    tracker.create("g1", "液环记忆治理与规则维护", session_id="s1")
    tracker.transition("g1", "active")
    orchestrator = OrchestratorCore(goal_tracker=tracker)

    contract = TaskContract(
        goal="另外补充液环记忆稳定性规则",
        metadata={"session_id": "s1"},
    )
    task = orchestrator.enqueue(contract)

    relation = task.decision["goal_relation"]
    assert relation["goal_id"] == "g1"
    assert relation["relation"] == "strengthen"


def test_enqueue_plan_records_goal_arbitration_when_tracker_present(tmp_path: Path):
    tracker = GoalTracker(root=tmp_path)
    tracker.create("g1", "液环记忆治理与规则维护", session_id="s1")
    tracker.transition("g1", "active")
    orchestrator = OrchestratorCore(goal_tracker=tracker)
    contract = TaskContract(
        goal="另外补充液环记忆稳定性规则",
        metadata={"session_id": "s1"},
    )
    plan = SimpleNamespace(
        contract=contract,
        bids=[],
        context={},
        label="expand",
        label_zh="追加",
        confidence=0.82,
        capability="general-execute",
        auth_level="local-write",
        fallback="main_direct",
        needs_clarification=False,
        route=None,
        agent_id="doubao",
    )

    task = orchestrator.enqueue_plan(plan)

    relation = task.decision["goal_relation"]
    arbitration = plan.context["arbitration"]
    assert relation["goal_id"] == "g1"
    assert relation["relation"] == "strengthen"
    assert arbitration["action"] == "attach_existing_goal"
    assert arbitration["attach"] is True
    assert task.decision["intent"]["arbitration"] == arbitration
