"""债务 17 离线评估计数器回归。

边界：计数器只读离线夹具；未冻结口径的指标不计分；不产生线上质量结论、
不接入训练 / 校准 / 阈值标定，不采集运行期样本。
"""
from __future__ import annotations

import json
from pathlib import Path

from liquid_loop_orchestrator import intent_eval

REPO_ROOT = Path(__file__).resolve().parents[1]
DRAFT = REPO_ROOT / "experiments/intent_engine/audit_20261213/intent_eval_metric_draft.json"


def _rows() -> list[dict]:
    return [
        {"fixture_id": "f1", "expected_label": "query", "actual_label": "query", "scenario": "read-only"},
        {"fixture_id": "f2", "expected_label": "execute", "actual_label": "query", "scenario": "action"},
        {"fixture_id": "f3", "expected_label": "continue", "actual_label": None, "scenario": "missing-actual"},
        {"fixture_id": "f4", "actual_label": "meta", "scenario": "missing-expected"},
        {
            "fixture_id": "f5",
            "expected_label": "reset",
            "actual_label": "reset",
            "negative_sample": True,
            "scenario": "negative",
        },
    ]


def test_scored_accuracy_counts_only_labeled_cases_with_fixture_trace() -> None:
    report = intent_eval.evaluate_rows(_rows(), frozenset({"intent_accuracy"}))
    acc = report["metrics"]["intent_accuracy"]

    assert report["evaluation_kind"] == "offline_fixture"
    assert report["runtime_inference"] is False
    assert report["isolated"] == {"external_sample": False, "train_eligible": False, "split": "offline_eval"}
    assert report["case_count"] == 5
    # f1 命中、f2 未命中；f3 缺 actual、f4 缺 expected 不入分母；f5 负向样例照常计分。
    assert acc["status"] == "scored"
    assert acc["numerator"] == 2
    assert acc["denominator"] == 3
    assert acc["score"] == round(2 / 3, 4)
    assert acc["missing_case_ids"] == ["f3", "f4"]

    by_id = {row["fixture_id"]: row for row in acc["cases"]}
    assert by_id["f1"]["outcome"] is True and by_id["f1"]["counted"] is True
    assert by_id["f2"]["outcome"] is False and by_id["f2"]["counted"] is True
    assert by_id["f3"]["reason"] == "missing_actual_label" and by_id["f3"]["counted"] is False
    assert by_id["f4"]["reason"] == "missing_expected_label" and by_id["f4"]["counted"] is False
    assert by_id["f5"]["negative_sample"] is True and by_id["f5"]["outcome"] is True


def test_unfrozen_metrics_keep_zero_denominator_and_null_score() -> None:
    report = intent_eval.evaluate_rows(_rows())
    for metric_id in ("overexecution", "clarify_appropriateness", "injection_intercept"):
        metric = report["metrics"][metric_id]
        assert metric["status"] == "awaiting_definition"
        assert metric["numerator"] == 0
        assert metric["denominator"] == 0
        assert metric["score"] is None
        assert all(row["outcome"] is None and row["counted"] is False for row in metric["cases"])


def test_draft_metric_ids_align_with_counter_registry() -> None:
    draft = json.loads(DRAFT.read_text(encoding="utf-8"))
    draft_ids = {metric["metric_id"] for metric in draft["metrics"]}
    assert draft_ids == intent_eval.METRIC_IDS
    # 草稿三项仍为待冻结；计数器已冻结口径与草稿状态保持一致。
    draft_status = {metric["metric_id"]: metric["status"] for metric in draft["metrics"]}
    for metric_id in intent_eval.METRIC_IDS:
        if metric_id in intent_eval.SCORED_METRICS:
            assert draft_status[metric_id] == "awaiting_definition"
        else:
            assert draft_status[metric_id] == "awaiting_definition"


def test_unknown_metric_rejected_without_side_effects() -> None:
    try:
        intent_eval.evaluate_rows(_rows(), frozenset({"not_a_metric"}))
        raise AssertionError("unknown metric should raise ValueError")
    except ValueError:
        pass
