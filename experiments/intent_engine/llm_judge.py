"""用本机 4B 做判别，而不是当 embedder。

思路：相似度天然分不开 C4 与 C16 —— 前者是「两个不同对象的相似规则」，
后者是「同一规则换说法」，两者余弦必然都高。要分开只能靠「主体是否同一」
这个判断，那是推理，不是向量运算。

所以这里让模型直接回答「是不是同一个对象的同一条规则的不同说法」。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import argparse

from mlx_lm import generate, load

MPATH = "/Volumes/Fishbook/models/Qwen3.5-4B-MLX-4bit"
CASES = Path("/Volumes/Fishbook/液环/liquidloop-core/experiments/rule_supersession/cases.json")

SYS = (
    "你是规则去重器。判断 B 是不是 A 所描述的那条规则的新版本。\n"
    "算「是」：B 对 A 的同一条规则做了修改（改数值、改条件、换措辞、换同义词），或只是换了一种说法。\n"
    "算「否」：A 和 B 说的是两个不同对象各自的规定，或两条互不相干的规则。\n"
    "只回答「是」或「否」，不要解释。"
)


def ask(model, tok, old: str, new: str) -> bool:
    user = f"A：{old}\nB：{new}\n它们描述的是同一个对象的同一条规则吗？"
    msgs = [{"role": "system", "content": SYS}, {"role": "user", "content": user}]
    try:
        try:
            prompt = tok.apply_chat_template(msgs, add_generation_prompt=True,
                                             tokenize=False, enable_thinking=False)
        except TypeError:
            prompt = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)
    except Exception:
        prompt = f"{SYS}\n\n{user}\n答："
    out = generate(model, tok, prompt=prompt, max_tokens=6, verbose=False).strip()
    return bool(re.match(r"^\s*是", out))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=MPATH)
    a = ap.parse_args()
    raw = json.loads(CASES.read_text(encoding="utf-8"))
    cases = raw["cases"] if isinstance(raw, dict) and "cases" in raw else raw
    model, tok = load(a.model)

    rows = []
    for c in cases:
        es = c["entries"]
        old, new = es[-2]["content"], es[-1]["content"]
        pred = ask(model, tok, old, new)
        rows.append({"id": c["id"], "mode": c["mode"], "pred": pred,
                     "want": c["mode"] == "supersede"})

    print(f"{'case':5} {'mode':12} {'pred':6} {'want':6} {'ok'}")
    tp = tn = 0
    for r in rows:
        ok = r["pred"] == r["want"]
        tp += int(ok and r["want"])
        tn += int(ok and not r["want"])
        tag = "  ← 留出" if r["id"] == "C16" else ""
        print(f"{r['id']:5} {r['mode']:12} {str(r['pred']):6} {str(r['want']):6} {'✓' if ok else '✗'}{tag}")

    npos = sum(1 for r in rows if r["want"])
    nneg = len(rows) - npos
    print(f"\nTPR {tp}/{npos}  TNR {tn}/{nneg}  平衡 {(tp/npos + tn/nneg)/2:.3f}")
    flagged = [r["id"] for r in rows if not r["pred"] == r["want"]]
    print("错判:", flagged if flagged else "无")


if __name__ == "__main__":
    main()