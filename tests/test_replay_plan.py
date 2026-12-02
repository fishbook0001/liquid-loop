"""确定性重放计划（蒸馏 RoboAgentLab，军师 #03 candidate03）。"""
import pytest

from liquid_loop.dsh_reversible import ReversibleRegistry
from liquid_loop.replay_plan import (
    ReplayAnchorMismatch, ReplayPlanError, build_plan, check_anchors, run_replay,
)


def _plan():
    return build_plan(
        "p1",
        [{"tool": "memory_recall", "args": {"query": "x"}},
         {"tool": "memory_write", "args": {"summary": "y"}}],
        anchors={"workspace": "/tmp/ws", "version": "2.4.0"},
        source="session-1",
    )


def test_export_three_formats():
    plan = _plan()
    assert plan.export("units")[0]["unit"] == "memory_recall"
    assert plan.export("tools")["tool_calls"][1]["tool"] == "memory_write"
    code = plan.export("code")
    assert code.count("_tool(") == 2


def test_replay_executes_in_order():
    calls = []

    def executor(tool, args):
        calls.append((tool, args))
        return {"ok": True, "result": tool}

    out = run_replay(_plan(), executor, {"workspace": "/tmp/ws", "version": "2.4.0"})
    assert out["status"] == "replayed"
    assert out["executed"] == 2
    assert [c[0] for c in calls] == ["memory_recall", "memory_write"]


def test_anchor_mismatch_aborts_before_any_call():
    calls = []

    def executor(tool, args):
        calls.append(tool)
        return {"ok": True}

    with pytest.raises(ReplayAnchorMismatch):
        run_replay(_plan(), executor, {"workspace": "/tmp/other", "version": "2.4.0"})
    assert calls == []


def test_anchor_missing_aborts():
    with pytest.raises(ReplayAnchorMismatch):
        check_anchors(_plan(), {"workspace": "/tmp/ws"})


def test_step_failure_stops_and_registers_undo():
    effects = ReversibleRegistry("test")
    undone = []

    def executor(tool, args):
        if tool == "memory_write":
            return {"ok": False}
        return {"ok": True, "undo": lambda: undone.append("recall")}

    out = run_replay(_plan(), executor,
                     {"workspace": "/tmp/ws", "version": "2.4.0"}, effects=effects)
    assert out["status"] == "step_failed"
    assert out["executed"] == 2
    effects.dispose()
    assert undone == ["recall"]


def test_empty_plan_rejected():
    with pytest.raises(ReplayPlanError):
        build_plan("empty", [])


def test_recall_pipeline_replay_path():
    from liquid_loop.recall_pipeline import RecallPipeline

    def executor(tool, args):
        return {"ok": True, "result": tool}

    pipe = RecallPipeline([], replay_plan=_plan(), replay_executor=executor,
                          replay_anchors={"workspace": "/tmp/ws", "version": "2.4.0"})
    r = pipe("anything")
    assert r.strategy == "replay"
    assert r.replay_status == "replayed"
    assert len(r.replay_results) == 2


def test_recall_pipeline_mismatch_raises():
    from liquid_loop.recall_pipeline import RecallPipeline

    pipe = RecallPipeline([], replay_plan=_plan(),
                          replay_executor=lambda t, a: {"ok": True},
                          replay_anchors={"workspace": "/tmp/ws", "version": "9.9.9"})
    with pytest.raises(ReplayAnchorMismatch):
        pipe("anything")
