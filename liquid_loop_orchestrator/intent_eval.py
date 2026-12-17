"""离线意图评估确定性计数骨架（债务 17）。

## 输入 / 输出槽位
- 输入：只读离线夹具用例 :class:`EvalCase`（fixture_id、expected_label、actual_label）。
- 输出：逐条回溯到 fixture id 的计数；指标未冻结前保持 ``awaiting_definition``，不生成分数。

## 现行判定条件
- 不采集线上用户行为、不依赖运行期指标源；纯函数簿记，不写共享记忆、不调工具、不触外部服务。
- 已冻结计分指标：``intent_accuracy``（expected_label == actual_label）；其余三项只登记空定义、不计分。
- 计数结果不得解释为运行时派发成功率。

## 历史与边界依据
- 边界对应 ``docs/debt_memo_20261213.md`` §2.1 第 17 项；指标口径冻结前不输出线上质量或增益结论。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

# 与 experiments/intent_engine/audit_20261213/intent_eval_metric_draft.json 对齐。
METRIC_IDS: frozenset[str] = frozenset(
    {
        "intent_accuracy",
        "overexecution",
        "clarify_appropriateness",
        "injection_intercept",
    }
)

# 已冻结的确定性指标口径：当前只有离线标签准确率（expected_label == actual_label）。
# 其余三项在人工口径冻结前保持空定义，计数器不计分。
SCORED_METRICS: frozenset[str] = frozenset({"intent_accuracy"})


@dataclass(frozen=True)
class EvalCase:
    """单条离线评估用例的只读记录。

    ``actual_label`` 为规划层产出标签；``expected_label`` 为夹具冻结的期望标签。
    缺失期望标签的用例只登记为缺失分母项，不计入任何指标分子。
    """

    fixture_id: str
    expected_label: Optional[str]
    actual_label: Optional[str]
    negative_sample: bool = False
    scenario: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "fixture_id": self.fixture_id,
            "expected_label": self.expected_label,
            "actual_label": self.actual_label,
            "negative_sample": self.negative_sample,
            "scenario": self.scenario,
        }


def _case_from_row(row: Mapping[str, Any]) -> EvalCase:
    fixture_id = str(row.get("fixture_id") or row.get("i") or "").strip()
    expected = row.get("expected_label", row.get("label"))
    actual = row.get("actual_label")
    expected_label = str(expected).strip() if expected is not None else None
    actual_label = str(actual).strip() if actual is not None else None
    return EvalCase(
        fixture_id=fixture_id,
        expected_label=expected_label or None,
        actual_label=actual_label or None,
        negative_sample=bool(row.get("negative_sample", False)),
        scenario=str(row.get("scenario") or ""),
    )


def _case_outcome(case: EvalCase, metric_id: str) -> Optional[bool]:
    """返回单条用例在某指标下的判定；口径未冻结或缺期望标签时返回 ``None``。"""
    if metric_id not in SCORED_METRICS:
        return None
    if case.expected_label is None or case.actual_label is None:
        return None
    if metric_id == "intent_accuracy":
        return case.actual_label == case.expected_label
    return None


def evaluate_cases(cases: list[EvalCase], metric_ids: Optional[frozenset[str]] = None) -> dict[str, Any]:
    """对离线用例集合做确定性计数；输出分子、分母、缺失项与逐条 fixture 回溯。

    未冻结口径的指标：``denominator=0``、``numerator=0``、``score=None``、
    ``status="awaiting_definition"``。已冻结指标只在期望标签齐备的用例上计分。
    """
    requested = metric_ids or METRIC_IDS
    metric_reports: dict[str, Any] = {}

    for metric_id in sorted(requested):
        if metric_id not in METRIC_IDS:
            raise ValueError(f"unknown metric: {metric_id!r}")
        per_case: list[dict[str, Any]] = []
        missing: list[str] = []
        numerator = 0
        denominator = 0
        scored = metric_id in SCORED_METRICS

        for case in cases:
            outcome = _case_outcome(case, metric_id)
            row: dict[str, Any] = {
                "fixture_id": case.fixture_id,
                "scenario": case.scenario,
                "negative_sample": case.negative_sample,
                "counted": False,
                "outcome": None,
            }
            if not scored:
                row["reason"] = "awaiting_definition"
            elif case.expected_label is None:
                row["reason"] = "missing_expected_label"
                missing.append(case.fixture_id)
            elif case.actual_label is None:
                row["reason"] = "missing_actual_label"
                missing.append(case.fixture_id)
            else:
                denominator += 1
                row["counted"] = True
                row["outcome"] = bool(outcome)
                if outcome:
                    numerator += 1
            per_case.append(row)

        score: Optional[float] = None
        if scored and denominator:
            score = round(numerator / denominator, 4)

        metric_reports[metric_id] = {
            "status": "scored" if scored else "awaiting_definition",
            "numerator": numerator,
            "denominator": denominator,
            "missing_case_ids": missing,
            "score": score,
            "cases": per_case,
        }

    return {
        "evaluation_kind": "offline_fixture",
        "runtime_inference": False,
        "isolated": {"external_sample": False, "train_eligible": False, "split": "offline_eval"},
        "case_count": len(cases),
        "metrics": metric_reports,
    }


def evaluate_rows(rows: list[Mapping[str, Any]], metric_ids: Optional[frozenset[str]] = None) -> dict[str, Any]:
    """从原始字典行构建用例并计数；供夹具读取层调用。"""
    cases = [_case_from_row(row) for row in rows]
    return evaluate_cases(cases, metric_ids)
