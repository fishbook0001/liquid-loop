"""bounded_replan.py — 有界重规划闸（蒸馏 TacoMAS, arXiv:2605.09539）

TacoMAS 的慢拓扑循环只做两件事：**隔 K 轮才动一次**、**一次只做一处 birth–death 编辑**。
它同时给了理论理由：编辑率无界时，多智能体协作会震荡，收敛不到稳定均衡。

这里只搬这两条约束，不搬它的多智能体框架：

    不变量：计划/结构只在慢循环改；两次改动至少隔 min_interval 步；
            单次改动至多 max_changes 处（增、删、换各算一处）。

用法：
    from liquid_loop.bounded_replan import bounded_replan

    d = bounded_replan(prev_tick=0, prev_items=["a", "b"], tick=8, items=["a", "b", "c"])
    d.ok        # True
    d.reason    # "ok" / "initial_plan" / "no_change" / "replan_too_fast:..." / ...

设计边界：
    - 纯标准库，零 LLM，不做语义判断——只比条目的增删；
    - 不含业务策略：K 与单次改动上限由调用方给；
    - 首帧（prev_tick is None）放行：建计划不是改计划。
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
