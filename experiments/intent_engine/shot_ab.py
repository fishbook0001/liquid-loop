"""few-shot 对比：给 4B 两个标注示例，看能否把 0.708 推上去。

公平性约束：示例取 C1（应判是）与 C4（应判否），这两个 case 从两种模式的
统计里同时剔除，只在剩余 16 个上比较。否则 few-shot 的成绩会被示例本身撑高。
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from mlx_lm import generate, load

CASES = Path("/Volumes/Fishbook/液环/liquidloop-core/experiments/rule_supersession/cases.json")
MPATH = "/Volumes/Fishbook/models/Qwen3.5-4B-MLX-4bit"
DEMO = ("C1", True), ("C4", False)
SYS = (
    "你是规则去重器。判断 B 是不是 A 所描述的那条规则的新版本。\n"
    "算「是」：B 对 A 的同一条规则做了修改（改数值、改条件、换措辞、换同义词），或只是换了一种说法。\n"
    "算「否」：A 和 B 说的是两个不同对象各自的规定，或两条互不相干的规则。\n"
    "只回答「是」或「否」，不要解释。"
)


def build(tok, old, new, demos):
    msgs = [{"role": "system", "content": SYS}]
    for a, b, ans in demos:
        msgs.append({"role": "user", "content": f"A：{a}\nB：{b}"})
        msgs.append({"role": "assistant", "content": "是" if ans else "否"})
    msgs.append({"role": "user", "content": f"A：{old}\nB：{new}"})
    try:
        return tok.apply_chat_template(msgs, add_generation_prompt=True,
                                       tokenize=False, enable_thinking=False)
    except TypeError:
        return tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=MPATH)
    a = ap.parse_args()

    raw = json.loads(CASES.read_text(encoding="utf-8"))
    cases = raw["cases"] if isinstance(raw, dict) and "cases" in raw else raw
    by_id = {c["id"]: c for c in cases}

    demos = []
    for cid, ans in DEMO:
        c = by_id[cid]
        demos.append((c["entries"][-2]["content"], c["entries"][-1]["content"], ans))

    skip = {cid for cid, _ in DEMO}
    model, tok = load(a.model)

    def run(use_demos):
        res = {}
        for c in cases:
            if c["id"] in skip:
                continue
            old, new = c["entries"][-2]["content"], c["entries"][-1]["content"]
            p = build(tok, old, new, demos if use_demos else [])
            out = generate(model, tok, prompt=p, max_tokens=6, verbose=False).strip()
            res[c["id"]] = bool(re.match(r"^\s*是", out))
        return res

    base = run(False)
    shot = run(True)

    print(f"{'case':5} {'want':6} {'0-shot':7} {'few':6}")
    tp0 = tn0 = tp1 = tn1 = npos = nneg = 0
    for c in cases:
        cid = c["id"]
        if cid in skip:
            continue
        want = c["mode"] == "supersede"
        b, s = base[cid], shot[cid]
        if want:
            npos += 1
        else:
            nneg += 1
        tp0 += int(b == want and want); tn0 += int(b == want and not want)
        tp1 += int(s == want and want); tn1 += int(s == want and not want)
        print(f"{cid:5} {str(want):6} {str(b):7} {str(s):6}"
              f"  {'✓' if b == want else '✗'} {'✓' if s == want else '✗'}")

    print(f"\n0-shot  TPR {tp0}/{npos} TNR {tn0}/{nneg} 平衡 {(tp0/npos + tn0/nneg)/2:.3f}")
    print(f"few-shot TPR {tp1}/{npos} TNR {tn1}/{nneg} 平衡 {(tp1/npos + tn1/nneg)/2:.3f}")


if __name__ == "__main__":
    main()