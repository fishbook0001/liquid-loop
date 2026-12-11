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
    hits, grey, disjoint = [], [], 0
    for i, (x, y) in enumerate(pairs, 1):
        # 三态：supersede 判重，insufficient 判不准，disjoint 确实不同。
        # 默认配置下 insufficient 只来自「剥完不足 20 字」这类结构性缺口，
        # 不来自分数灰区——灰区在当前模型上没有判别力，默认关闭，
        # 详见 liquid_loop/intent/semantic.py 里 LOW_BAND 的说明。
        dec, score, _ = m.judge3(y["body"], [x["body"]])
        if dec == "supersede":
            hits.append({"a": x["id"], "b": y["id"], "score": round(score, 4),
                         "len_a": x["len"], "len_b": y["len"]})
        elif dec == "insufficient":
            # 默认配置下 insufficient 只来自「新句/旧句剥完不足 20 字」，
            # 不是分数灰区（灰区默认关闭，见 semantic.LOW_BAND 的说明）。
            grey.append({"a": x["id"], "b": y["id"], "score": round(score, 4),
                         "len_a": x["len"], "len_b": y["len"]})
        else:
            disjoint += 1
        if i % 200 == 0:
            print("  ...%d/%d" % (i, len(pairs)))

    dt = time.time() - t0
    rate = len(hits) / len(pairs) * 100 if pairs else 0
    print("\n耗时 %.1fs（%.1f 对/秒）" % (dt, len(pairs) / dt if dt else 0))
    print("判重（误覆写面）：%d 对 / %d = %.2f%%" % (len(hits), len(pairs), rate))
    if grey:
        print("判不准（剥完正文不足 20 字，非分数灰区）：%d 对 = %.2f%%"
              % (len(grey), len(grey) / len(pairs) * 100 if pairs else 0))
    print("明确不同：%d 对" % disjoint)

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
        "grey": len(grey), "grey_rate_pct": round(
            len(grey) / len(pairs) * 100 if pairs else 0, 2),
        # 字段名沿用 grey 是为了不打断已有读取方，但语义已经变了：
        # 以前是「分数落在我圈的手调窗口里」，现在是「剥完正文不足 20 字」。
        # 下游按灰区比例解读这个数会得出完全不同的结论，所以显式标出来。
        "grey_kind": "structural_short_body",
        "grey_detail": grey,
        "disjoint": disjoint, "elapsed_s": round(dt, 1),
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