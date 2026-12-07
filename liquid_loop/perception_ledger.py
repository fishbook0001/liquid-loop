#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""perception_ledger: 感知错误账本（2026-11-08 从 WorkBuddy cog_perception_ledger 迁移）

用法:
  from perception_ledger import record_perception_error, list_perception_errors, perception_stats

  record_perception_error(klass="contract_field", desc="recall 传错字段",
                          caught_by="self", recovered=True, evidence="LC_493")
  list_perception_errors(klass="contract_field", limit=10)
  perception_stats()  # 按 klass 统计

设计原则:
  - 只追加，不覆盖（JSONL）
  - fail-open：写入失败不阻塞主流程
  - 独立文件，不碰 state.json
"""
import json
import os
import sys
from datetime import datetime, timezone, timedelta

_CST = timezone(timedelta(hours=8))
LEDGER_PATH = os.path.join(
    os.path.expanduser("~/.liquidloop/memory/.liquid"),
    "cog_perception_ledger.jsonl",
)

# 合法 klass（可扩展）
VALID_KLASS = {
    "contract_field",       # 契约字段误用
    "symbolic_link",        # 符号链接误判
    "verification_skip",    # 验证跳过
    "count_caliber",        # 计数口径漂移
    "index_integrity_probe",# 索引完整性缺失
    "context_loss",         # 上下文丢失
    "tool_misuse",          # 工具误用
    "permission_bypass",    # 权限绕过
    "intent_misread",       # 意图识别偏差（按字面执行缺隐含范围推断）
    "other",
}


def record_perception_error(klass: str, desc: str, caught_by: str = "self",
                            recovered: bool = True, evidence: str = "") -> dict:
    """记录一条感知错误。fail-open：写入失败返回 ok=False 不抛异常。"""
    if klass not in VALID_KLASS:
        klass = "other"
    entry = {
        "ts": datetime.now(_CST).isoformat(timespec="seconds"),
        "klass": klass,
        "desc": desc,
        "caught_by": caught_by,
        "recovered": recovered,
        "evidence": evidence,
    }
    try:
        os.makedirs(os.path.dirname(LEDGER_PATH), exist_ok=True)
        with open(LEDGER_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return {"ok": True, "entry": entry}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def list_perception_errors(klass: str = None, limit: int = 20) -> list:
    """按 klass 过滤列出感知错误（最新在前）。"""
    if not os.path.exists(LEDGER_PATH):
        return []
    out = []
    try:
        with open(LEDGER_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if klass and d.get("klass") != klass:
                    continue
                out.append(d)
    except Exception:
        return []
    return list(reversed(out))[:limit]


def perception_stats() -> dict:
    """按 klass 统计感知错误分布。"""
    from collections import Counter
    c = Counter()
    total = 0
    try:
        with open(LEDGER_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                c[d.get("klass", "other")] += 1
                total += 1
    except Exception as e:
        sys.stderr.write(f"[perception_ledger] 统计读取失败: {type(e).__name__}: {e}\n")
    return {"total": total, "by_klass": dict(c.most_common())}


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "stats":
        print(json.dumps(perception_stats(), ensure_ascii=False, indent=2))
    elif len(sys.argv) > 1 and sys.argv[1] == "list":
        klass = sys.argv[2] if len(sys.argv) > 2 else None
        for e in list_perception_errors(klass):
            print(json.dumps(e, ensure_ascii=False))
    else:
        print("用法: perception_ledger.py [stats|list [klass]]")
