"""查询期当前态前提拦截（STALE/CUPMem Premise Resistance 的本地纯规则映射）。

只判断一条证据能否作为作答前提：
- 未归档、未被软取代、未失效、未被观察期拒绝；
- 不属于上一轮裁定仍未解决（UNKNOWN / unresolved-current）的候选。

模块不做相似度检索、不调用 LLM；过滤结果保留原对象，零删除、零改写。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Optional


@dataclass(frozen=True)
class PremiseFilter:
    """前提过滤结果：retained 可进入当前态，excluded 附排除原因留审计。"""

    retained: list[Any] = field(default_factory=list)
    excluded: list[dict[str, str]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"retained": self.retained, "excluded": self.excluded}


def _evidence_id(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("memory_id") or item.get("id") or "")
    return str(getattr(item, "id", "") or "")


def exclusion_reason(item: Any, unresolved_ids: Iterable[str] = ()) -> str:
    """返回排除原因；空字符串表示可作为当前前提。"""
    evidence_id = _evidence_id(item)
    if unresolved_ids and evidence_id in set(unresolved_ids):
        return "unresolved-current"
    if getattr(item, "archived", False):
        return "archived"
    if getattr(item, "superseded_by", ""):
        return "superseded"
    if getattr(item, "invalidated_at", ""):
        return "invalidated"
    if getattr(item, "evolve_status", "") == "rejected":
        return "rejected"
    return ""


def filter_premises(items: Iterable[Any], unresolved_ids: Optional[Iterable[str]] = None) -> PremiseFilter:
    """过滤证据列表，返回当前态可用证据与被排除审计记录。"""
    unresolved = set(unresolved_ids or ())
    retained: list[Any] = []
    excluded: list[dict[str, str]] = []
    for item in items:
        reason = exclusion_reason(item, unresolved)
        if reason:
            excluded.append({"memory_id": _evidence_id(item), "reason": reason})
        else:
            retained.append(item)
    return PremiseFilter(retained=retained, excluded=excluded)
