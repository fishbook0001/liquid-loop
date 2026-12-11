"""A/B：judge（二值）vs judge3（三态）在 18 个标注 case 上的真实差别。

必须把两件事分开看，否则很容易自我说服：
  1. 布尔判定变没变。judge3 是 judge 的严格投影，理论上 0 变化——这里实证。
  2. 布尔不变的前提下，有没有多出可复核信息。只有这一项才算增益。

跑两组配置：
  default  — LOW_BAND 关闭，灰区不产生。这是线上默认。
  gray     — 显式设 low_band=0.65，看灰区在标注集上到底圈住了什么。
             这不是推荐配置，是为了证明「灰区在当前模型上无判别力」。

无方向的 case（dual / cross_agent）双向都测：任一方向超阈才算判重，两个方向都
低于下界才算明确不同。只看单方向会把反例放过去。

输出到 live/ab_three_state.json。
"""

from __future__ import annotations

import json
from pathlib import Path

CASES = Path("/Volumes/Fishbook/液环/liquidloop-core/experiments/rule_supersession/cases.json")
OUT = Path(__file__).parent / "live" / "ab_three_state.json"
GRAY = 0.65


def pair_dec(m, a, b, low_band=None):
    """双向判一对，返回 (decision, best_score)。

    dual / cross_agent 的 case 没有方向，两个方向都得测：只看 a→b 会把反例放过去。
    单方向 case 也走这里，保证全表口径一致。
    """
    r1 = m.judge3(a, [b], low_band=low_band)
    r2 = m.judge3(b, [a], low_band=low_band)
    decs = (r1[0], r2[0])
    if "supersede" in decs:
        dec = "supersede"
    elif "insufficient" in decs:
        dec = "insufficient"
    else:
        dec = "disjoint"
    return dec, max(r1[1], r2[1])


def pair_bool(m, a, b):
    """与 pair_dec 同口径的布尔判定：任一方向超阈值即 True。

    基线必须和新方法同口径，否则「布尔一致率」是在比两种不同的问法，不是比两种判定。
    """
    return bool(m.judge(a, [b])[0] or m.judge(b, [a])[0])


def main() -> int:
    from liquid_loop.intent.semantic import SemanticMatcher

    data = json.loads(CASES.read_text(encoding="utf-8"))
    m = SemanticMatcher()

    rows, agree = [], 0
    for c in data["cases"]:
        expect = c["mode"] == "supersede"
        new_key = c.get("new_key") or ""
        if new_key:
            new = next(e["content"] for e in c["entries"] if e["key"] == new_key)
            olds = [e["content"] for e in c["entries"] if e["key"] != new_key]
            b = m.judge(new, olds)[0]
            d0, s2, _ = m.judge3(new, olds)
            d1, _, _ = m.judge3(new, olds, low_band=GRAY)
        else:
            a, b_ = c["entries"][0]["content"], c["entries"][1]["content"]
            # 基线也必须双向，否则是拿单方向问法和双向问法比一致率，结论没意义。
            b = pair_bool(m, a, b_)
            d0, s2 = pair_dec(m, a, b_)
            d1, _ = pair_dec(m, a, b_, low_band=GRAY)

        if b == (d0 == "supersede"):
            agree += 1
        rows.append({
            "id": c["id"], "form": c["form"], "mode": c["mode"],
            "expect_supersede": expect, "judge": b,
            "judge3_default": d0, "judge3_gray65": d1, "score": round(s2, 4),
        })

    n = len(rows)
    correct = sum(1 for r in rows
                  if (r["judge3_default"] == "supersede") == r["expect_supersede"])
    print(f"case={n}  布尔一致={agree}/{n}  judge3 默认二值准确={correct}/{n}")
    for r in rows:
        print("  %-4s expect=%-5s judge=%-5s d0=%-12s gray65=%-12s %.4f  %s"
              % (r["id"], r["expect_supersede"], r["judge"], r["judge3_default"],
                 r["judge3_gray65"], r["score"], r["form"]))

    by = {}
    for r in rows:
        by[r["judge3_gray65"]] = by.get(r["judge3_gray65"], 0) + 1
    print("gray65 分布:", by)

    # 默认配置下有变化吗？没有就没有 ab-gate 可谈。
    changed = [r["id"] for r in rows if r["judge3_default"] != r["judge3_gray65"]]
    print(f"默认 vs gray65 判不同的 case: {len(changed)} {changed}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "cases": n, "bool_agree": agree, "default_correct": correct,
        "gray_band": GRAY, "gray_dist": by, "gray_changed": changed, "rows": rows,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print("已写", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())