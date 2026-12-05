"""
Harness 重跑对照闸（Harness Rerun Gate）
来源：arXiv:2610.04433v2《What Does a Harness Buy? Tokens, Mostly.》
      山东大学 Yangze Liu / Zhongyi Han，2026-11-18。
核心：换 harness 的通过率变化常与同配置重跑同量级；先测重跑噪声，再判定候选改动。

边界：本模块只做“是否有超出重跑噪声的通过率变化”的判定，不替代
      成本账本、失败分类或安全审计；也不把“没有显著差异”解释为“没有价值”。
"""

from __future__ import annotations

from collections import defaultdict
from itertools import combinations
from typing import Any, Iterable

DEFAULT_MIN_TASKS = 20
DEFAULT_MIN_REPEATS = 3
DEFAULT_EQUIVALENCE_BAND = 2.0


def _normalize(runs: Iterable[dict[str, Any]]) -> dict[str, list[bool]]:
    """把扁平 trial 记录归一为 {task_id: [passed, ...]}。

    每条记录至少包含 task_id 与 passed；run_id 可选，仅用于文档可读性。
    """
    grouped: dict[str, list[bool]] = defaultdict(list)
    for record in runs:
        if "task_id" not in record:
            raise ValueError("each run record needs task_id")
        grouped[str(record["task_id"])].append(bool(record.get("passed", False)))
    return dict(grouped)


def _flip_rate(left: Iterable[bool], right: Iterable[bool]) -> float:
    """两组重复运行中，结果不一致的配对占比。"""
    lvals = list(left)
    rvals = list(right)
    if not lvals or not rvals:
        return 0.0
    pairs = [(a, b) for a in lvals for b in rvals]
    flips = sum(1 for a, b in pairs if a != b)
    return flips / len(pairs)


def _mean_pass(grouped: dict[str, list[bool]], tasks: list[str]) -> float:
    rates = [sum(grouped.get(t, [])) / len(grouped[t]) for t in tasks if grouped.get(t)]
    return sum(rates) / len(rates) if rates else 0.0


def _within_flip(grouped: dict[str, list[bool]], tasks: list[str]) -> float:
    """同一配置内，多次重跑之间的翻转率。"""
    vals = []
    for task in tasks:
        obs = grouped.get(task, [])
        if len(obs) >= 2:
            pairs = list(combinations(obs, 2))
            vals.append(sum(1 for a, b in pairs if a != b) / len(pairs))
    return sum(vals) / len(vals) if vals else 0.0


def _cross_flip(
    left: dict[str, list[bool]], right: dict[str, list[bool]], tasks: list[str]
) -> float:
    """两套配置之间，跨配置配对的翻转率。"""
    vals = []
    for task in tasks:
        if left.get(task) and right.get(task):
            vals.append(_flip_rate(left[task], right[task]))
    return sum(vals) / len(vals) if vals else 0.0


def compare_with_rerun(
    baseline_runs: Iterable[dict[str, Any]],
    candidate_runs: Iterable[dict[str, Any]],
    tasks: Iterable[str] | None = None,
    *,
    equivalence_band: float = DEFAULT_EQUIVALENCE_BAND,
    min_tasks: int = DEFAULT_MIN_TASKS,
    min_repeats: int = DEFAULT_MIN_REPEATS,
) -> dict[str, Any]:
    """比较候选 harness 与基线 harness，先扣除同配置重跑噪声。

    in:
      baseline_runs: 扁平 trial 列表，每条 {task_id, passed}；
                     同一 task 至少重复 min_repeats 次。
      candidate_runs: 同上，候选 harness 的 trial。
      tasks: 可选任务 id 列表；省略时用两者交集。
    out:
      {delta_pass_rate, rerun_flip_rate, harness_flip_rate, verdict,
       n_tasks, n_baseline, n_candidate, equivalence_band}
    edge:
      - 任务数 < min_tasks 或任一 task 重复次数 < min_repeats -> insufficient
      - 候选任务与基线任务不一致 -> insufficient，不静默丢弃
      - 没有可比较任务 -> insufficient
    """
    base = _normalize(baseline_runs)
    cand = _normalize(candidate_runs)
    expected = list(dict.fromkeys(str(t) for t in tasks)) if tasks is not None else []
    if not expected:
        expected = sorted(set(base) & set(cand))
    else:
        missing = [t for t in expected if t not in base or t not in cand]
        if missing:
            return {
                "delta_pass_rate": 0.0,
                "rerun_flip_rate": 0.0,
                "harness_flip_rate": 0.0,
                "verdict": "insufficient",
                "n_tasks": len(expected),
                "n_baseline": sum(len(v) for v in base.values()),
                "n_candidate": sum(len(v) for v in cand.values()),
                "equivalence_band": float(equivalence_band),
                "reason": f"missing tasks in baseline/candidate: {missing[:5]}",
            }

    if len(expected) < min_tasks:
        return {
            "delta_pass_rate": 0.0,
            "rerun_flip_rate": 0.0,
            "harness_flip_rate": 0.0,
            "verdict": "insufficient",
            "n_tasks": len(expected),
            "n_baseline": sum(len(v) for v in base.values()),
            "n_candidate": sum(len(v) for v in cand.values()),
            "equivalence_band": float(equivalence_band),
            "reason": f"need >= {min_tasks} tasks, got {len(expected)}",
        }

    thin = [
        t for t in expected
        if len(base.get(t, [])) < min_repeats or len(cand.get(t, [])) < min_repeats
    ]
    if thin:
        return {
            "delta_pass_rate": 0.0,
            "rerun_flip_rate": 0.0,
            "harness_flip_rate": 0.0,
            "verdict": "insufficient",
            "n_tasks": len(expected),
            "n_baseline": sum(len(v) for v in base.values()),
            "n_candidate": sum(len(v) for v in cand.values()),
            "equivalence_band": float(equivalence_band),
            "reason": f"need >= {min_repeats} repeats on every task; thin: {thin[:5]}",
        }

    delta = (_mean_pass(cand, expected) - _mean_pass(base, expected)) * 100.0
    rerun_flip = _within_flip(base, expected)
    harness_flip = _cross_flip(base, cand, expected)

    if delta > equivalence_band:
        verdict = "candidate_effect"
    elif delta < -equivalence_band:
        verdict = "candidate_regression"
    else:
        verdict = "no_effect"

    return {
        "delta_pass_rate": round(delta, 4),
        "rerun_flip_rate": round(rerun_flip, 4),
        "harness_flip_rate": round(harness_flip, 4),
        "verdict": verdict,
        "n_tasks": len(expected),
        "n_baseline": sum(len(v) for v in base.values()),
        "n_candidate": sum(len(v) for v in cand.values()),
        "equivalence_band": float(equivalence_band),
    }
