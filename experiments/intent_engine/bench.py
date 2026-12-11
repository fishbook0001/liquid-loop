"""最终评测：归一化 + bge mean pooling + 阈值。

口径说明（与历史结论对齐的关键）：
  - mean pooling 严格按 attention_mask 加权，逐条单独编码，杜绝 padding 污染。
  - 覆写 case 的分数 = 新句与 old_keys 里每条旧句的最大相似度。
  - 对照组（dual / cross_agent）的分数 = write_probe 新写入与全部 entries 的最大相似度，
    它们考的是「新写入与旧记忆无关时不该覆写」，不是「两条平行规则互相区分」。
"""

from __future__ import annotations

import json
from pathlib import Path

from liquid_loop.intent.normalize import normalize
from liquid_loop.intent.semantic import SemanticMatcher

BASE = Path("/Volumes/Fishbook/液环/liquidloop-core/experiments")
THRESH = 0.75


def main():
    m = SemanticMatcher()
    pairs = [json.loads(l) for l in (BASE / "intent_engine/pairs_real.jsonl").open(encoding="utf-8")]
    cases = json.loads((BASE / "rule_supersession/cases.json").read_text(encoding="utf-8"))["cases"]

    def sc(a, b):
        return m.score(normalize(a), normalize(b))

    real = [sc(p["a"], p["b"]) for p in pairs]

    rows = []
    for c in cases:
        byk = {e["key"]: e["content"] for e in c["entries"]}
        if c.get("new_key"):
            new = byk[c["new_key"]]
            olds = [byk[k] for k in c["old_keys"]]
        else:
            new = c["write_probe"]["content"]
            olds = [e["content"] for e in c["entries"]]
        s = max(sc(new, o) for o in olds)
        rows.append((c["id"], c["mode"], c["form"], s))

    print(f"{'id':4s} {'mode':11s} {'score':>7s} {'期望':>4s} {'判定':>4s}  form")
    tp = tn = fp = fn = 0
    for cid, mode, form, s in rows:
        want = mode == "supersede"
        got = s >= THRESH
        mark = "✓" if want == got else "✗"
        if want and got: tp += 1
        elif want and not got: fn += 1
        elif not want and got: fp += 1
        else: tn += 1
        print(f"{cid:4s} {mode:11s} {s:7.4f} {str(want):>5s} {str(got):>5s}  {mark} {form}")

    pos, neg = tp + fn, tn + fp
    print(f"\n阈值 {THRESH}: TP {tp} FN {fn} FP {fp} TN {tn}")
    print(f"  TPR {tp/pos:.3f}  TNR {tn/neg:.3f}  平衡 {(tp/pos + tn/neg)/2:.3f}  准确 { (tp+tn)/len(rows):.3f}")

    print(f"\n真实对 62: [{min(real):.4f}, {max(real):.4f}] mean {sum(real)/len(real):.4f}"
          f"  过阈值 {sum(1 for x in real if x >= THRESH)}/62")

    best = None
    for t in [i / 1000 for i in range(300, 999)]:
        a = sum(1 for _, md, _, s in rows if md == "supersede" and s >= t)
        b = sum(1 for _, md, _, s in rows if md != "supersede" and s < t)
        bal = (a / pos + b / neg) / 2
        if best is None or bal > best[0]:
            best = (bal, t, a / pos, b / neg)
    print(f"理论最优: 阈值 {best[1]:.3f} 平衡 {best[0]:.3f} (TPR {best[2]:.3f})")
    print("注：理论最优阈值贴着负例上沿，工程上不取，取 0.75 换取零误覆写。")


if __name__ == "__main__":
    main()