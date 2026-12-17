"""写入期四态裁定：把证据冲突映射到封闭状态决策。

## 输入 / 输出槽位
- 输入：``relation``（support / contradiction）、``loser_id``、``winner_id``、``invalidated``、
  ``replacement_present``。
- 输出 ``Adjudication``：``decision``、``reason``、``loser_id``、``winner_id``、``action_hint``、``unresolved``。
- 决策封闭集：KEEP / STALE / REPLACE / UNKNOWN。

## 现行判定条件
- contradiction + 存在胜出证据 → REPLACE（action_hint=supersede，unresolved=False）。
- contradiction + 无胜出证据 → UNKNOWN（旧证据暂不作当前前提，unresolved=True）。
- 非冲突且 ``invalidated`` → STALE（留作历史，退出当前前提）。
- 其余 → KEEP。
- 纯 stdlib 规则、不调用 LLM；关系与胜出证据由调用方显式传入，模块不解析自然语言冲突。

## 历史与边界依据
- 映射自 STALE/CUPMem 证据状态；软取代动作由上层执行，本模块只给裁定与 action_hint。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Optional

DECISIONS = ("KEEP", "STALE", "REPLACE", "UNKNOWN")


@dataclass(frozen=True)
class Adjudication:
    """一次裁定的可解释结果。"""

    decision: str
    reason: str
    loser_id: str = ""
    winner_id: str = ""
    action_hint: str = "noop"
    unresolved: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def adjudicate(
    *,
    relation: str = "",
    loser_id: str = "",
    winner_id: str = "",
    invalidated: bool = False,
    replacement_present: Optional[bool] = None,
) -> Adjudication:
    """根据显式关系裁定旧证据去向。

    relation: ``support`` / ``contradiction``；缺省按相容处理。
    invalidated: 旧状态被观察标记为失效，但尚无确定替代证据。
    replacement_present: 显式覆盖「胜出证据是否可用」；缺省由 winner_id 推导。
    """
    rel = (relation or "").strip().lower()
    has_winner = bool(winner_id)
    if replacement_present is None:
        replacement_present = has_winner

    if rel == "contradiction":
        if has_winner and replacement_present:
            return Adjudication(
                "REPLACE",
                "冲突已有确定胜出证据，软取代旧证据",
                loser_id=loser_id,
                winner_id=winner_id,
                action_hint="supersede",
                unresolved=False,
            )
        return Adjudication(
            "UNKNOWN",
            "冲突尚未解决，旧证据暂不得作为当前前提",
            loser_id=loser_id,
            winner_id=winner_id,
            action_hint="hold",
            unresolved=True,
        )

    if invalidated:
        return Adjudication(
            "STALE",
            "旧状态已失效但无确定替代证据，留作历史、退出当前前提",
            loser_id=loser_id,
            winner_id=winner_id,
            action_hint="archive-historical",
            unresolved=False,
        )

    return Adjudication(
        "KEEP",
        "新观察与旧状态相容，保留旧证据",
        loser_id=loser_id,
        winner_id=winner_id,
        action_hint="noop",
        unresolved=False,
    )
