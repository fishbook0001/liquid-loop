"""写入期四态状态裁定（STALE/CUPMem 到液环现有证据状态的确定性映射）。

四态封闭契约：
  KEEP     新观察与旧状态相容，旧证据保留为活跃。
  STALE    旧状态已失效，但没有确定替代证据；留作历史，退出当前前提。
  REPLACE  冲突已有确定胜出证据，由上层执行软取代（supersede）。
  UNKNOWN  冲突尚未解决；旧证据暂不得作为当前前提，等待后续证据。

纪律：纯 stdlib 规则、不调用 LLM；关系与胜出证据由调用方显式传入，模块不解析自然语言冲突。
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
