"""有界重规划闸：限制计划改动的频率与单次改动处数。

## 输入 / 输出槽位
- 输入：上一 tick 与当前 tick、上一计划条目与当前条目；输出判定结果 ``ok`` 与 ``reason``。

## 现行判定条件
- 两次改动至少隔 ``min_interval`` 步；单次改动至多 ``max_changes`` 处（增、删、换各算一处）。
- 纯标准库、零 LLM、不做语义判断，只比条目增删；K 与改动上限由调用方给定。
- 首帧（prev_tick is None）放行：建计划不是改计划。

## 历史与边界依据
- 蒸馏 TacoMAS（arXiv:2605.09539）；只搬慢拓扑循环两条约束，不搬多智能体框架。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Sequence, Tuple

DEFAULT_MIN_INTERVAL = 4
DEFAULT_MAX_CHANGES = 1


class UnboundedReplan(ValueError):
    """计划改动越界：太频繁或一次改太多。调用方须显式 force 才能越过。"""


@dataclass(frozen=True)
class ReplanDecision:
    """重规划决策：是否放行、原因、编辑操作与增删条目。"""
    ok: bool
    reason: str
    edit_ops: int = 0
    added: Tuple[str, ...] = ()
    removed: Tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "reason": self.reason,
            "edit_ops": self.edit_ops,
            "added": list(self.added),
            "removed": list(self.removed),
        }


def _norm(items: Iterable[str]) -> Tuple[str, ...]:
    """去空、去首尾空白、按首次出现去重，保序。"""
    seen = set()
    out = []
    for raw in items or ():
        s = str(raw).strip()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return tuple(out)


def bounded_replan(
    prev_tick: Optional[int],
    prev_items: Sequence[str],
    tick: int,
    items: Sequence[str],
    min_interval: int = DEFAULT_MIN_INTERVAL,
    max_changes: int = DEFAULT_MAX_CHANGES,
) -> ReplanDecision:
    """判定一次计划发布是否允许。纯函数，不持有状态。"""
    tick = int(tick)
    if min_interval < 0 or max_changes < 0:
        raise ValueError("min_interval / max_changes 不能为负")

    new = _norm(items)
    if prev_tick is None:
        return ReplanDecision(True, "initial_plan", 0, new, ())

    old = _norm(prev_items)
    if tick < int(prev_tick):
        return ReplanDecision(False, f"tick_regressed:{tick}<{prev_tick}")
    if set(new) == set(old):
        return ReplanDecision(True, "no_change")

    added = tuple(x for x in new if x not in set(old))
    removed = tuple(x for x in old if x not in set(new))
    # 删一条加一条 = 换了一处，按 1 处算；加两条 = 2 处。
    edit_ops = max(len(added), len(removed))

    gap = tick - int(prev_tick)
    if gap < min_interval:
        return ReplanDecision(
            False, f"replan_too_fast:{gap}<{min_interval}", edit_ops, added, removed
        )
    if edit_ops > max_changes:
        return ReplanDecision(
            False, f"replan_too_many_changes:{edit_ops}>{max_changes}", edit_ops, added, removed
        )
    return ReplanDecision(True, "ok", edit_ops, added, removed)
