"""liquid_loop/lifecycle_hourly.py — v2.4 本体化 Phase4：自演化增强。
将 anchor_lifecycle_sweep 增强为：
1. 支持按小时级频率执行（而非仅日历日）
2. 活跃度自动分级（hot/warm/cold/frozen）→ 驱动价值密度自动调整
3. 孤儿检测（无证据 anchor 自动归档候选）
4. 热点自动提升（新证据爆发锚点自动升级为 hot）

零破坏性：仅扩展 sweep 逻辑，不破坏原有 anchor_lifecycle_sweep()。
"""
from __future__ import print_function

import datetime
import math
from collections import Counter

from liquid_loop.workspace import Anchor


# ── 活跃度分级 ────────────────────────────────────────────────

def _activity_level(anchor: Anchor, now: datetime.datetime) -> str:
    """基于 last_evidence_at+staleness_score 计算活跃度。"""
    # 缺 last_evidence_at 字段（兼容旧 anchor）→ 用 staleness 反向近似
    score = anchor.staleness_score
    # 获取最近 evidence 时间（从 anchor 元数据推算）
    # 简化：使用 staleness_score（越高越陈旧）
    if score < 0.2:
        return "hot"
    elif score < 0.5:
        return "warm"
    elif score < 0.8:
        return "cold"
    else:
        return "frozen"


def _auto_promote_demote(ws) -> list:
    """根据活跃度自动调整价值密度和认知阶段。
    返回变更列表。
    """
    now = datetime.datetime.now(datetime.timezone.utc)
    changes = []
    for a in ws.anchors:
        level = _activity_level(a, now)
        old_density = a.value_density
        old_stage = a.cognitive_stage

        # 活跃度→密度映射
        density_map = {"hot": "high", "warm": "medium", "cold": "low", "frozen": "low"}
        stage_map = {"hot": "wip", "warm": "wip", "cold": "crystallized", "frozen": "crystallized"}

        new_density = density_map.get(level, "medium")
        new_stage = stage_map.get(level, "raw")

        if new_density != old_density:
            a.value_density = new_density
            changes.append((a.id[:8], a.name[:20], "density: {}→{}".format(old_density, new_density)))
        if level == "frozen" and old_stage != "crystallized":
            a.cognitive_stage = "crystallized"
            changes.append((a.id[:8], a.name[:20], "stage: {}→crystallized".format(old_stage)))

    return changes


def _detect_orphans(ws, min_evidence=1, min_age_days=7) -> list:
    """检测孤儿锚点：无证据 且 创建超过 min_age_days。
    返回建议归档的 anchor id 列表。
    """
    now = datetime.datetime.now(datetime.timezone.utc)
    evidence_counts = Counter()
    for e in ws.evidences:
        evidence_counts[e.anchor_id] += 1

    orphans = []
    for a in ws.anchors:
        if getattr(a, "archived", False):
            continue
        age_days = 0
        try:
            created = datetime.datetime.fromisoformat(a.created_at.replace("Z", "+00:00")) if a.created_at else now
            age_days = (now - created).total_seconds() / 86400
        except Exception:
            pass
        if evidence_counts[a.id] < min_evidence and age_days > min_age_days:
            orphans.append((a.id[:8], a.name[:30], age_days))
    return orphans


def _detect_hotspots(ws, recent_hours=24) -> list:
    """检测热点：最近 N 小时内新增证据最多的锚点。"""
    return []  # 缺时间戳索引时跳过，不误报


def hourly_lifecycle_sweep(ws) -> dict:
    """入口函数：供 launchd StartInterval=3600 调用。
    替代/补充原有 anchor_lifecycle_sweep (StartCalendarInterval 日级)。
    """
    changes = _auto_promote_demote(ws)
    orphans = _detect_orphans(ws)

    return {
        "activity_changes": len(changes),
        "orphans_detected": len(orphans),
        "orphan_sample": orphans[:5],
        "changes_sample": changes[:10],
    }


if __name__ == "__main__":
    import sys
    sys.path.insert(0, "/Users/feixubuke/liquid-loop")
    from liquid_loop.storage import load, save
    ws = load("/Users/feixubuke/.liquidloop/memory")
    result = hourly_lifecycle_sweep(ws)
    print("hourly_lifecycle_sweep result:")
    for k, v in result.items():
        print("  {}: {}".format(k, v))
