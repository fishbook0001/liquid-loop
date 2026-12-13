"""ProSPECT 本地规则子集：前后状态一致性守卫测试。

只覆盖无 LLM、无数据库、无训练的确定性规则；LLM 验证器、恢复 Agent 与全轨迹重规划不落地。
"""
from __future__ import annotations

from liquid_loop_orchestrator.contract import TaskContract
from liquid_loop_orchestrator.orchestrator import OrchestratorCore
from liquid_loop_orchestrator.progress_guard import (
    GuardAction,
    ProgressState,
    GuardReport,
    precheck_action,
    postcheck_result,
)


def _contract() -> TaskContract:
    return TaskContract(
        goal="核对源笔记并生成摘要",
        inputs=["source-note"],
        boundaries=["不修改源笔记"],
        acceptance=["truthy"],
        stop=[],
    )


def _action(**overrides: object) -> GuardAction:
    fields: dict[str, object] = {
        "name": "read_note",
        "arguments": {"note": "source-note"},
        "required_inputs": ["source-note"],
        "updated_inputs": [],
        "claim": "读取源笔记并形成摘要依据",
    }
    fields.update(overrides)
    return GuardAction(**fields)  # type: ignore[arg-type]


def _state() -> ProgressState:
    return ProgressState(facts={"source-note": "原始笔记内容"})


def test_precheck_grounded_first_action_passes() -> None:
    report = precheck_action(_contract(), _action(), _state())

    assert isinstance(report, GuardReport)
    assert report.passed is True
    assert report.phase == "preaction"
    assert report.risks == []


def test_precheck_missing_required_input_flagged() -> None:
    action = _action(required_inputs=["missing-note"])

    report = precheck_action(_contract(), action, _state())

    assert report.passed is False
    assert any(r.category == "entity_grounding" for r in report.risks)


def test_precheck_repeated_exact_action_flagged() -> None:
    state = _state()
    first = precheck_action(_contract(), _action(), state)
    second = precheck_action(_contract(), _action(), state)

    assert first.passed is True
    assert second.passed is False
    assert any(r.category == "redundant_transition" for r in second.risks)


def test_postcheck_supported_preserving_result_passes() -> None:
    state = _state()
    action = _action()

    report = postcheck_result(
        _contract(),
        action,
        {"text": "摘要", "updated_inputs": []},
        state,
    )

    assert report.passed is True
    assert report.phase == "postaction"
    assert report.risks == []


def test_postcheck_unsupported_update_flagged() -> None:
    action = _action(updated_inputs=["unknown-record"])

    report = postcheck_result(
        _contract(),
        action,
        {"text": "摘要", "updated_inputs": ["unknown-record"]},
        _state(),
    )

    assert report.passed is False
    assert any(r.category == "unsupported_update" for r in report.risks)


def test_postcheck_fact_conflict_flagged() -> None:
    report = postcheck_result(
        _contract(),
        _action(),
        {"text": "摘要", "negated_facts": ["source-note"]},
        _state(),
    )

    assert report.passed is False
    assert any(r.category == "evidence_conflict" for r in report.risks)


def test_orchestrator_records_pre_and_post_guard_reports() -> None:
    oc = OrchestratorCore()
    task = oc.enqueue(_contract())
    action = _action()

    pre = oc.guard_action(task.task_id, action, _state())
    assert pre.passed is True
    assert oc.get(task.task_id).decision["progress_pre"]["passed"] is True

    done = oc.complete(task.task_id, {"text": "摘要", "updated_inputs": []})
    assert done.status == "done"
    assert done.decision["progress_post"]["passed"] is True


def test_orchestrator_blocks_unsupported_post_update() -> None:
    oc = OrchestratorCore()
    task = oc.enqueue(_contract())
    action = _action(updated_inputs=["unknown-record"])
    oc.guard_action(task.task_id, action, _state())

    failed = oc.complete(task.task_id, {"text": "摘要", "updated_inputs": ["unknown-record"]})

    assert failed.status == "failed"
    assert failed.decision["progress_post"]["passed"] is False
