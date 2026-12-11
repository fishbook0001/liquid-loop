#!/usr/bin/env python3
"""意图引擎 · 实战测试（真实规则库两两对撞）

18 条 case 是手工标定的，只能证明判据"在样例上成立"。实战要回答的是另一个问题：
把判据直接架到真实记忆库上，会造成多少破坏。

误覆写 = 丢数据，是这套引擎唯一的不可逆风险。所以这里不做准确率，只测破坏面：
对库里每两条规则跑一次语义判定，看有多少对会被判成"同一条规则"。

真实库里的规则本是各自独立的，被判重即误报。判重对全部落盘供人工核验。

用法：
    cd liquidloop-core
    PYTHONPATH=. python3 experiments/intent_engine/live_test.py
    PYTHONPATH=. python3 experiments/intent_engine/live_test.py --threshold 0.80
    PYTHONPATH=. python3 experiments/intent_engine/live_test.py --write   # 落 live/latest.json
"""

import argparse
import itertools
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

STATE = pathlib.Path("/Volumes/Fishbook/液环/liquidloop-state/memory/.liquid/state.json")
OUT_DIR = pathlib.Path(__file__).resolve().parent / "live"


def load_rules():
    """取活跃、非空、有正文的 evidence。空壳与已覆写的不参与。"""
    data = json.loads(STATE.read_text(encoding="utf-8"))
    rules = []
    for ev in data.get("evidences") or []:
        if ev.get("superseded_by") or ev.get("invalidated_at") or ev.get("archived"):
            continue
        body = (ev.get("content") or "").strip()
        if len(body) < 40:
            continue
        rules.append({"id": ev.get("id"), "anchor": ev.get("anchor_id"),
                      "len": len(body), "body": body})
    return rules


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--threshold", type=float, default=0.75)
    ap.add_argument("--max-pairs", type=int, default=0)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--top", type=int, default=10)
    a = ap.parse_args()

    from liquid_loop.intent.semantic import SemanticMatcher

    rules = load_rules()
    print("规则数：%d（活跃且有正文）" % len(rules))
    if len(rules) < 2:
        print("规则不足 2 条，无法对撞")
        return 2

    pairs = list(itertools.combinations(rules, 2))
    if a.max_pairs:
        pairs = pairs[: a.max_pairs]
    print("对撞对数：%d，阈值 %.2f" % (len(pairs), a.threshold))

    t0 = time.time()
    m = SemanticMatcher(threshold=a.threshold)
    hits, grey = [], []
    for i, (x, y) in enumerate(pairs, 1):
        novel, score, _ = m.judge(y["body"], [x["body"]])
        if novel:  # judge 返回 True 表示"是同一条规则"
            hits.append({"a": x["id"], "b": y["id"], "score": round(score, 4),
                         "len_a": x["len"], "len_b": y["len"]})
        elif score >= a.threshold - 0.10:
            grey.append({"a": x["id"], "b": y["id"], "score": round(score, 4)})
        if i % 200 == 0:
            print("  ...%d/%d" % (i, len(pairs)))

    dt = time.time() - t0
    rate = len(hits) / len(pairs) * 100 if pairs else 0
    print("\n耗时 %.1fs（%.1f 对/秒）" % (dt, len(pairs) / dt if dt else 0))
    print("判重（误覆写面）：%d 对 / %d = %.2f%%" % (len(hits), len(pairs), rate))
    print("灰区（阈值-0.10 内）：%d 对" % len(grey))

    if hits:
        print("\n判重对（前 %d，需人工核验是否真重复）：" % min(a.top, len(hits)))
        byid = {r["id"]: r for r in rules}
        for h in sorted(hits, key=lambda x: -x["score"])[: a.top]:
            print("  %.4f  %s ↔ %s  (%d/%d 字)" % (
                h["score"], h["a"][:8], h["b"][:8], h["len_a"], h["len_b"]))
            print("        A: %s" % byid[h["a"]]["body"][:70].replace("\n", " "))
            print("        B: %s" % byid[h["b"]]["body"][:70].replace("\n", " "))

    result = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "rules": len(rules), "pairs": len(pairs), "threshold": a.threshold,
        "hits": len(hits), "hit_rate_pct": round(rate, 2),
        "grey": len(grey), "elapsed_s": round(dt, 1),
        "hit_detail": sorted(hits, key=lambda x: -x["score"]),
    }
    if a.write:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        (OUT_DIR / "latest.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\n已写 live/latest.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())