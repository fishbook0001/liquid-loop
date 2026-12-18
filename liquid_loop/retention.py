# -*- coding: utf-8 -*-
"""记忆阶梯最小落地：tier/level 为 strength 派生视图，快升慢降。

## 输入 / 输出槽位
- 输入：记忆强度与用户重要性标记；输出：派生 tier/level 视图（不落库）与升降级结果。

## 现行判定条件
- tier/level 是 strength 的派生视图，不落库；用户明示重要写入 floor_tier，日切不得穿透；快升慢降：升 ≤2 级/日，降 1 级/次，核心层不衰减。

## 历史与边界依据
- 军师调研 #2 · 2026-12-02；来源抖音「大肥鱼记忆阶梯」图文（AURABOT 记忆插件 No.01/2026，未开源）；契约见 reports/doubao/junshi_doubao_20261202_02_大肥鱼记忆阶梯机制拆解.md §六；只落三条原则，不复制 5×10 的 50 格状态。
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Tuple

# 半开区间 [lo, hi)；strength 恰在 hi 时归上一层。
BANDS: dict[str, Tuple[float, float]] = {
    "core": (0.88, 1.0),
    "important": (0.72, 0.88),
    "normal": (0.60, 0.72),
    "minor": (0.45, 0.60),
    "edge": (0.0, 0.45),
}
ORDER = ("edge", "minor", "normal", "important", "core")
RANK = {name: i for i, name in enumerate(ORDER)}
DECAY_MIN_DAYS = 5
DAILY_DROP_PROB = 0.30
COLLAPSE_PROB = {8: 0.05, 9: 0.08, 10: 0.12}  # 仅对边缘层生效
MAX_UP_PER_DAY = 2


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _tier_of_strength(strength: float) -> str:
    s = _clamp(strength)
    if s >= 1.0:
        return "core"
    for name, (lo, hi) in BANDS.items():
        if lo <= s < hi:
            return name
    return "edge"


def tier_of(strength: float, declared_floor: Optional[str] = None) -> Tuple[str, int]:
    """strength -> (tier, level)；level 1 最牢、10 最松。纯函数，不持久化。"""
    s = _clamp(strength)
    tier = _tier_of_strength(s)
    lo, hi = BANDS[tier]
    pos = (hi - s) / (hi - lo) if hi > lo else 0.0
    level = max(1, min(10, 1 + int(pos * 10)))
    if declared_floor in RANK and RANK[declared_floor] > RANK[tier]:
        tier, level = declared_floor, 1
    return tier, level


def _band_top(tier: str) -> float:
    """落进该层时最靠内的强度（= 该层 1 级）。"""
    hi = BANDS[tier][1]
    return 1.0 if tier == "core" else hi - 1e-9


def _step(tier: str) -> float:
    lo, hi = BANDS[tier]
    return (hi - lo) / 10.0


@dataclass
class MemoryItem:
    """记忆条目：强度、召回时间、当日召回/强化、分层、衰减状态与元数据。"""
    id: str
    strength: float = 0.50
    last_recall_at: Optional[datetime] = None
    recalls_today: int = 0
    ups_today: int = 0
    floor_tier: Optional[str] = None
    faded: bool = False
    meta: dict = field(default_factory=dict)

    @property
    def tier(self) -> str:
        return tier_of(self.strength, self.floor_tier)[0]

    @property
    def level(self) -> int:
        return tier_of(self.strength, self.floor_tier)[1]


def declare_importance(item: MemoryItem, quote: str, floor_tier: Optional[str] = None) -> dict:
    """用户明示重要：默认抬一层并落该层 1 级；可显式指定地板；不占当日额度。"""
    if not quote or not quote.strip():
        raise ValueError("declare_importance 需要用户原话作为证据")
    cur = item.tier
    if floor_tier is not None:
        if floor_tier not in RANK:
            raise ValueError(f"未知 floor_tier: {floor_tier}")
        floor = floor_tier if RANK[floor_tier] > RANK[cur] else cur
    else:
        floor = ORDER[min(RANK[cur] + 1, RANK["core"])]
    before = (cur, item.level)
    item.floor_tier = floor
    item.strength = _band_top(floor)
    item.faded = False
    return {"id": item.id, "before": before, "after": (floor, 1), "quote": quote.strip()}


def recall(item: MemoryItem, now: datetime, declared: bool = False, quote: str = "") -> dict:
    """召回一次：内移 1 级；同日最多升 2 级；不跨层（跨层只走明示重要）。"""
    if declared:
        return declare_importance(item, quote)
    if item.last_recall_at and item.last_recall_at.date() == now.date():
        item.recalls_today += 1
    else:
        item.recalls_today, item.ups_today = 1, 0

    before = (item.tier, item.level)
    changed = False
    if item.ups_today < MAX_UP_PER_DAY and item.tier != "core":
        tier = item.tier
        target = min(_band_top(tier), item.strength + _step(tier))
        if target > item.strength + 1e-12:
            item.strength = target
            item.ups_today += 1
            changed = True
    item.last_recall_at = now
    return {"id": item.id, "before": before, "after": (item.tier, item.level), "changed": changed}


def apply_tick(item: MemoryItem, now: datetime, rng: Optional[random.Random] = None) -> dict:
    """日切：5 天未召回才开始掉；降只 1 级；外层可整层跌；地板不可穿透；核心不衰减。"""
    before = (item.tier, item.level)
    if item.last_recall_at is None:
        item.last_recall_at = now
        return {"id": item.id, "before": before, "after": before, "changed": False}

    days = (now.date() - item.last_recall_at.date()).days
    if days < DECAY_MIN_DAYS:
        return {"id": item.id, "before": before, "after": before, "changed": False,
                "reason": f"days={days} < {DECAY_MIN_DAYS}"}

    tier = item.tier
    if tier == "core" or item.floor_tier == "core":
        return {"id": item.id, "before": before, "after": before, "changed": False,
                "reason": "core_no_decay"}

    rng = rng or random.Random()
    level = item.level
    changed = False
    if level >= 8 and tier == "edge" and rng.random() < COLLAPSE_PROB[level]:
        item.strength = 0.0
        item.faded = True
        changed = True
    elif rng.random() < DAILY_DROP_PROB:
        item.strength = _clamp(item.strength - _step(tier), BANDS[tier][0], 1.0)
        changed = True
        nxt = _tier_of_strength(item.strength)
        if RANK[nxt] > RANK[tier]:  # 掉出本层：落下一层 1 级
            item.strength = _band_top(nxt)
        if item.floor_tier and RANK[_tier_of_strength(item.strength)] < RANK[item.floor_tier]:
            item.strength = _band_top(item.floor_tier)
            item.faded = False
    return {"id": item.id, "before": before, "after": (item.tier, item.level),
            "changed": changed, "faded": item.faded}


def shadow_report(items: list[MemoryItem], now: datetime, rng: Optional[random.Random] = None) -> dict:
    """影子运行：只出报表不改状态，供一周对照。"""
    rng = rng or random.Random(0)
    out = []
    for it in items:
        snap = MemoryItem(**{**it.__dict__, "meta": dict(it.meta)})
        r = apply_tick(snap, now, rng)
        out.append({"id": it.id, "before": r["before"], "after": r["after"],
                    "changed": r["changed"], "faded": snap.faded})
    return {"total": len(items), "changed": sum(1 for x in out if x["changed"]), "items": out}


# 供接活门 import 的显式别名
__all__ = ["tier_of", "declare_importance", "recall", "apply_tick", "shadow_report", "MemoryItem"]
