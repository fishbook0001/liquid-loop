"""在同一条真实规则上做「单点数值覆写」，造可控正例。

为什么这个才是有效正例：上一版用同义词替换，改完分数 0.99–1.00，测的是「两句话
几乎一样时像不像」，没有信息量。这里改的是**语义取值**——阈值、次数、时长、比例。
改完之后确实还是同一条规则，只是版本变了，这才是「应当覆写」的本来面目。

可验证性：每对都记录改了哪个数字、从什么改到什么，人工一眼能核。不是让模型自己
说「我改了但语义没变」。

刻意不碰的两类数字：
  1. URL 里的数字——那是路径，改了不是规则变更
  2. 日期（YYYY-MM-DD / YYYY/MM/DD）——改日期确实也是变更，但它会让「版本时间」
     这个轴和「取值」这个轴混在一起，先单独隔离，免得一个指标说不清两件事。

输出 live/supersede_set.json。
"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

OUT = Path(__file__).parent / "live" / "supersede_set.json"

URL = re.compile(r"https?://\S+")
DATE = re.compile(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{4}\.\d{1,2}\.\d{1,2}")
NUM = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.])")


def candidates(text: str) -> list[tuple[int, str]]:
    """返回可改数字的 (位置, 原值)，排除 URL 与日期内的。"""
    banned = set()
    for m in URL.finditer(text):
        banned.update(range(m.start(), m.end()))
    for m in DATE.finditer(text):
        banned.update(range(m.start(), m.end()))
    out = []
    for m in NUM.finditer(text):
        if m.start() in banned or m.end() - 1 in banned:
            continue
        out.append((m.start(), m.group(1)))
    return out


def bump(val: str) -> str:
    """把数值改成一个明显不同的值，且保持原来的量级形态。"""
    if "." in val:
        n = float(val)
        return f"{n * 0.5:.{len(val.split('.')[1])}f}" if n else "0.5"
    n = int(val)
    if n == 0:
        return "2"
    if n < 10:
        return str(n + 5)
    if n < 100:
        return str(n + 10)
    return str(n * 2)


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--per-rule", type=int, default=2)
    a = ap.parse_args()

    from experiments.intent_engine.live_test import load_rules

    rng = random.Random(20261211)
    rules = load_rules()
    items, skipped = [], []
    for r in rules:
        cs = candidates(r["body"])
        if not cs:
            skipped.append(r["id"])
            continue
        picks = rng.sample(cs, min(a.per_rule, len(cs)))
        for pos, val in picks:
            new_val = bump(val)
            mutated = r["body"][:pos] + new_val + r["body"][pos + len(val):]
            if mutated == r["body"]:
                continue
            items.append({
                "src_id": r["id"], "anchor": r["anchor"],
                "old": r["body"], "new": mutated,
                "changed": {"from": val, "to": new_val},
            })

    print("规则 %d 条，无可用数字 %d 条，生成覆写对 %d 对"
          % (len(rules), len(skipped), len(items)))

    from liquid_loop.intent.semantic import SemanticMatcher

    m = SemanticMatcher()
    hits = 0
    for it in items:
        dec, score, _ = m.judge3(it["new"], [it["old"]])
        it["score"] = round(score, 4)
        it["hit"] = dec == "supersede"
        hits += it["hit"]

    n = len(items) or 1
    print("判重召回：%d / %d = %.2f%%（阈值 %.2f）"
          % (hits, len(items), hits / n * 100, m.threshold))
    miss = [x for x in items if not x["hit"]]
    if miss:
        print("漏判 %d 对，最低分前 3：" % len(miss))
        for x in sorted(miss, key=lambda y: y["score"])[:3]:
            print("  %.4f  %s→%s  %s" % (x["score"], x["changed"]["from"],
                                          x["changed"]["to"], x["src_id"][:8]))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "pairs": len(items), "recall_pct": round(hits / n * 100, 2),
        "threshold": m.threshold, "skipped": skipped, "items": items,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print("已写", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())