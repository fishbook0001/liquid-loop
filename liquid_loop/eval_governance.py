"""评测治理三原语：分片隔离、豁免理由、对照臂判定。

## 输入 / 输出槽位
- 输入：评测任务集合与状态；输出切分结果、泄漏 / 豁免 / 对照臂判定。

## 现行判定条件
- held-out 分片与 train 物理隔离，评测只采信隔离片。
- 闸门豁免须带实质理由；not_applicable 无理由视同未完成。
- 增益必须归因到被移除的机制（无机制对照臂），而非改前 / 改后差异。
- 纯判定与切分；不持有状态、不发网络请求、不写盘。

## 历史与边界依据
- 来源 HKUDS/Game-Anything harness，军师调研 junshi_doubao_20261208_03。
"""
from __future__ import annotations

import math
import random
from typing import Any, Callable, Iterable

NOT_APPLICABLE_STATUS = {
    "not_applicable", "not applicable", "n/a", "na", "不适用", "免检",
}
PLACEHOLDER_REASONS = {
    "", "-", "—", "待定", "暂无", "后续", "n/a", "na", "tbd", "todo", "无",
}

__all__ = ["split_tasks", "detect_leak", "check_exempt", "pair_arms"]


def _task_key(task: Any) -> str:
    if isinstance(task, dict):
        return str(task.get("id") or task.get("task_id") or task.get("name") or "")
    return str(task)


def split_tasks(tasks: Iterable[Any], ratio: float = 0.2, seed: int = 7) -> tuple[list, list]:
    """确定性划分 (train, heldout)。

    in: 任务集（每项须有唯一 id）+ ratio ∈ (0,1) + 固定 seed
    out: (train, heldout)，同 seed 下可复现；heldout 至少 1 条、train 至少 1 条
    edge: 空集 / 缺 id / id 重复 / ratio 越界 → ValueError
    """
    items = list(tasks)
    if not items:
        raise ValueError("任务集为空，无法分片")
    if not 0 < ratio < 1:
        raise ValueError(f"ratio 必须在 (0,1) 内，收到 {ratio}")
    keys = [_task_key(t) for t in items]
    if any(not k for k in keys):
        raise ValueError("任务缺少 id，无法保证分片可复现")
    if len(set(keys)) != len(keys):
        raise ValueError("任务 id 重复，分片会产生泄漏")

    order = list(range(len(items)))
    random.Random(seed).shuffle(order)
    n_held = min(len(items) - 1, max(1, int(round(len(items) * ratio))))
    held_idx = set(order[:n_held])
    train = [t for i, t in enumerate(items) if i not in held_idx]
    held = [t for i, t in enumerate(items) if i in held_idx]
    return train, held


def detect_leak(train: Iterable[Any], held: Iterable[Any]) -> list[str]:
    """返回同时出现在 train 与 heldout 的任务 id（升序）。

    in: 两片任务集
    out: 交集 id 列表；空列表 = 无泄漏
    edge: 任一任务缺 id 时按空串参与比对（调用方应先经 split_tasks 校验）
    """
    train_keys = {_task_key(t) for t in train}
    held_keys = {_task_key(t) for t in held}
    return sorted(k for k in (train_keys & held_keys) if k)


def check_exempt(items: Iterable[dict]) -> list[dict]:
    """闸门豁免核验：not_applicable 必须带实质理由。

    in: 闸项集合，每项至少带 status；豁免项另带 reason
    out: 不合格项列表（index/field/status/reason）；空列表 = 全部合规
    edge: 理由为空、占位词（待定/暂无/后续/-/N/A…）或少于 3 字 → 判不合格
    """
    fails: list[dict] = []
    for i, it in enumerate(list(items)):
        status = str(it.get("status") or "").strip().lower()
        if status not in NOT_APPLICABLE_STATUS:
            continue
        reason = str(it.get("reason") or "").strip()
        low = reason.lower()
        if low in PLACEHOLDER_REASONS or len(reason) < 3:
            fails.append({
                "index": i,
                "field": str(it.get("field") or it.get("name") or ""),
                "status": status,
                "reason": reason,
            })
    return fails


def _sign_test_p(pos: int, n: int) -> float:
    """单侧精确符号检验：P(X >= pos | H0: p=0.5)。"""
    if n <= 0:
        return 1.0
    result: float = sum(math.comb(n, k) for k in range(pos, n + 1)) / (2 ** n)
    return result


def pair_arms(cases: Iterable[Any],
              run_with: Callable[[Any], Any],
              run_without: Callable[[Any], Any],
              metric: Callable[[Any], float],
              alpha: float = 0.05,
              min_pairs: int = 5) -> dict:
    """无机制对照臂：同一任务集 × {有机制, 去机制} 逐对求差并判决。

    in: 任务集、两臂执行器、把结果映射为数值的 metric
    out: {deltas, pairs, decision, detail}；decision ∈ improved/degraded/
         no_effect/insufficient_sample
    edge: 配对数 < min_pairs → insufficient_sample；全部差为 0 → no_effect
    """
    items = list(cases)
    deltas = [
        float(metric(run_with(c))) - float(metric(run_without(c)))
        for c in items
    ]
    pos = sum(1 for d in deltas if d > 0)
    neg = sum(1 for d in deltas if d < 0)
    n = pos + neg
    if n == 0:
        return {"deltas": deltas, "pairs": len(items), "decision": "no_effect",
                "detail": "全部配对差为零，无任何可观测差异"}
    if len(items) < min_pairs:
        return {"deltas": deltas, "pairs": len(items), "decision": "insufficient_sample",
                "detail": f"pairs={len(items)} < {min_pairs}，证据不足"}
    p = _sign_test_p(max(pos, neg), n)
    if p < alpha:
        decision = "improved" if pos > neg else "degraded"
        return {"deltas": deltas, "pairs": len(items), "decision": decision,
                "detail": f"{pos}胜/{neg}负 p={p:.4f} < α={alpha}"}
    return {"deltas": deltas, "pairs": len(items), "decision": "no_effect",
            "detail": f"{pos}胜/{neg}负 p={p:.4f} 未过 α={alpha}"}
