#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""noise_sweep: 清噪机制（2026-11-08 从「树洞」讨论迁移）

融合到梦境模式 Prune 阶段：
  1. 冲突扫描（contradicts 检测）
  2. 失效检测（索引完整性探针）
  3. 冗余检测（低价值 anchor）

用法:
  from noise_sweep import sweep_noise, NoiseReport
  report = sweep_noise()  # 返回 NoiseReport
  report.apply()          # 执行清理（标记/归档，不删除）

设计原则:
  - 可逆：标记/归档，不物理删除
  - fail-open：出错不阻塞
  - 独立文件，不碰 state.json 核心结构
"""
import json
import os
import sys
from datetime import datetime, timezone, timedelta

_CST = timezone(timedelta(hours=8))
STATE_FILE = os.path.join(
    os.path.expanduser("~/.liquidloop/memory/.liquid"),
    "state.json",
)
NOISE_REPORT_FILE = os.path.join(
    os.path.expanduser("~/.liquidloop/memory/.liquid"),
    "noise_report.json",
)


class NoiseReport:
    """清噪报告：冲突/失效/冗余三类"""

    def __init__(self):
        self.conflicts = []      # [{anchor_id, name, conflict_with, evidence}]
        self.invalid = []        # [{anchor_id, name, reason, evidence}]
        self.redundant = []      # [{anchor_id, name, reason, evidence}]
        self.ts = datetime.now(_CST).isoformat(timespec="seconds")

    def to_dict(self):
        return {
            "ts": self.ts,
            "conflicts": self.conflicts,
            "invalid": self.invalid,
            "redundant": self.redundant,
            "summary": {
                "conflicts": len(self.conflicts),
                "invalid": len(self.invalid),
                "redundant": len(self.redundant),
            },
        }

    def apply(self):
        """执行清理：归档冲突/失效 anchor（不物理删除）。"""
        if not os.path.exists(STATE_FILE):
            return {"ok": False, "error": "state.json not found"}
        try:
            d = json.load(open(STATE_FILE, encoding="utf-8"))
            archived_ids = set()
            for c in self.conflicts:
                archived_ids.add(c["anchor_id"])
            for i in self.invalid:
                archived_ids.add(i["anchor_id"])
            n = 0
            for a in d.get("anchors", []):
                if a.get("id") in archived_ids and not a.get("archived"):
                    a["archived"] = True
                    a["archived_at"] = self.ts
                    a["archive_reason"] = "noise_sweep"
                    n += 1
            # 备份 + 写入
            bak = STATE_FILE + f".bak_noise_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            import shutil
            shutil.copy2(STATE_FILE, bak)
            json.dump(d, open(STATE_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
            return {"ok": True, "archived": n, "backup": bak}
        except Exception as e:
            return {"ok": False, "error": str(e)}


def _load_state():
    if not os.path.exists(STATE_FILE):
        return None
    try:
        return json.load(open(STATE_FILE, encoding="utf-8"))
    except Exception:
        return None


def _scan_conflicts(d):
    """扫描 contradicts 关系（A contradicts B 且 A/B 都未 archived）。"""
    conflicts = []
    anchors = {a["id"]: a for a in d.get("anchors", [])}
    for r in d.get("relations", []):
        if r.get("relation_type") != "contradicts":
            continue
        src = anchors.get(r["source_id"])
        tgt = anchors.get(r["target_id"])
        if src and tgt and not src.get("archived") and not tgt.get("archived"):
            conflicts.append({
                "anchor_id": r["source_id"],
                "name": src.get("name", "?"),
                "conflict_with": tgt.get("name", "?"),
                "evidence": f"contradicts -> {tgt.get('name', '?')}",
            })
    return conflicts


def _scan_invalid(d):
    """失效检测：anchor 的 evidence_ids 指向不存在的 evidence。"""
    invalid = []
    ev_ids = {e["id"] for e in d.get("evidences", [])}
    for a in d.get("anchors", []):
        if a.get("archived"):
            continue
        ids = a.get("evidence_ids", [])
        if not ids:
            continue
        missing = [i for i in ids if i not in ev_ids]
        if len(missing) == len(ids):
            invalid.append({
                "anchor_id": a["id"],
                "name": a.get("name", "?"),
                "reason": "all_evidence_missing",
                "evidence": f"{len(missing)}/{len(ids)} evidence 不存在",
            })
    return invalid


def _scan_redundant(d):
    """冗余检测：低价值 anchor（value_density=low 且 stability<0.5 且无 evidence）。"""
    redundant = []
    ev_anchor_ids = {e.get("anchor_id") for e in d.get("evidences", []) if e.get("anchor_id")}
    for a in d.get("anchors", []):
        if a.get("archived"):
            continue
        if a["id"] in ev_anchor_ids:
            continue
        if a.get("value_density") == "low" and (a.get("stability") or 0) < 0.5:
            redundant.append({
                "anchor_id": a["id"],
                "name": a.get("name", "?"),
                "reason": "low_value_no_evidence",
                "evidence": f"density=low, stability={a.get('stability')}, no evidence",
            })
    return redundant


def sweep_noise(apply=False):
    """执行清噪扫描，返回 NoiseReport。apply=True 时归档冲突/失效。"""
    d = _load_state()
    if d is None:
        return NoiseReport()
    report = NoiseReport()
    report.conflicts = _scan_conflicts(d)
    report.invalid = _scan_invalid(d)
    report.redundant = _scan_redundant(d)
    # 落盘报告
    try:
        json.dump(report.to_dict(), open(NOISE_REPORT_FILE, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
    except Exception as e:
        sys.stderr.write(f"[noise_sweep] 报告落盘失败: {type(e).__name__}: {e}\n")
    if apply:
        report.apply_result = report.apply()
    return report


if __name__ == "__main__":
    import sys
    r = sweep_noise(apply="--apply" in sys.argv)
    s = r.to_dict()["summary"]
    print(f"清噪报告 @ {r.ts}")
    print(f"  冲突: {s['conflicts']}  失效: {s['invalid']}  冗余: {s['redundant']}")
    if r.conflicts:
        print("\n冲突样本:")
        for c in r.conflicts[:5]:
            print(f"  {c['name']} --contradicts--> {c['conflict_with']}")
    if r.invalid:
        print("\n失效样本:")
        for i in r.invalid[:5]:
            print(f"  {i['name']}: {i['evidence']}")
    if r.redundant:
        print("\n冗余样本:")
        for x in r.redundant[:5]:
            print(f"  {x['name']}: {x['evidence']}")
    if hasattr(r, "apply_result"):
        print(f"\n执行结果: {r.apply_result}")
