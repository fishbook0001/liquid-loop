"""保留物 A/B 评测（蒸馏 RoboAgentLab，军师 #03 candidate02）。"""
from liquid_loop.retrieval_benchmark import (
    run_retained_ab_eval,
    run_retained_retrieval_ab,
)


def _cases(n=8):
    return [{"id": f"c{i}"} for i in range(n)]


def test_retain_when_success_improves_without_cost():
    def runner(retained, case):
        return {"success": 1.0 if retained else 0.0, "steps": 3, "cost": 10}

    out = run_retained_ab_eval(_cases(), runner)
    assert out["decision"] == "retain"
    assert out["stats"]["success"]["mean"] == 1.0
    assert out["pairs"] == 8


def test_drop_when_success_flat_but_steps_worse():
    def runner(retained, case):
        return {"success": 1.0, "steps": 5 if retained else 3, "cost": 10}

    out = run_retained_ab_eval(_cases(), runner)
    assert out["decision"] == "drop"
    assert out["verdicts"]["steps"] == "degraded"


def test_drop_when_success_degrades():
    def runner(retained, case):
        return {"success": 0.0 if retained else 1.0, "steps": 3, "cost": 10}

    out = run_retained_ab_eval(_cases(), runner)
    assert out["decision"] == "drop"
    assert out["verdicts"]["success"] == "degraded"


def test_insufficient_sample_only_reports_direction():
    def runner(retained, case):
        return {"success": 1.0 if retained else 0.0}

    out = run_retained_ab_eval(_cases(3), runner, min_pairs=5)
    assert out["decision"] == "insufficient_sample"
    assert out["stats"]["success"]["mean"] == 1.0


def test_retrieval_ab_runs_and_counts_pairs():
    retained = [{"id": "skill_1", "name": "Marvis REA 逆向 SQLite",
                 "description": "Marvis REA 逆向 skill", "tags": ["retrieval"]}]
    out = run_retained_retrieval_ab(retained, scales=[100], strategies=["symbolic"])
    assert out["pairs"] == 6
    assert "recall" in out["stats"]
    assert out["decision"] in {"retain", "drop", "insufficient_sample"}
