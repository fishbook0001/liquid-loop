"""小模型判别器：用 HF 格式的 0.8B 做「B 是不是 A 那条规则的新版本」。

与 mlx 版同 prompt、同判据，只换推理后端，目的是验证：把 4B 降到 0.8B 后，
关键样本（C16）是否还站得住。贪心解码，结果确定，可复现。
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

CASES = Path("/Volumes/Fishbook/液环/liquidloop-core/experiments/rule_supersession/cases.json")
DEV = "mps" if torch.backends.mps.is_available() else "cpu"
SYS = (
    "你是规则去重器。判断 B 是不是 A 所描述的那条规则的新版本。\n"
    "算「是」：B 对 A 的同一条规则做了修改（改数值、改条件、换措辞、换同义词），或只是换了一种说法。\n"
    "算「否」：A 和 B 说的是两个不同对象各自的规定，或两条互不相干的规则。\n"
    "只回答「是」或「否」，不要解释。"
)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="/Volumes/Fishbook/models/Kev-0.8B/weights/Qwen3.5-0.8B-Base")
    a = ap.parse_args()

    tok = AutoTokenizer.from_pretrained(a.model)
    model = AutoModelForCausalLM.from_pretrained(a.model, dtype=torch.float16).to(DEV).eval()

    raw = json.loads(CASES.read_text(encoding="utf-8"))
    cases = raw["cases"] if isinstance(raw, dict) and "cases" in raw else raw

    rows = []
    for c in cases:
        es = c["entries"]
        old, new = es[-2]["content"], es[-1]["content"]
        msgs = [{"role": "system", "content": SYS},
                {"role": "user", "content": f"A：{old}\nB：{new}"}]
        try:
            p = tok.apply_chat_template(msgs, add_generation_prompt=True,
                                        tokenize=False, enable_thinking=False)
        except TypeError:
            p = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)
        ids = tok(p, return_tensors="pt").to(DEV)
        with torch.no_grad():
            out = model.generate(**ids, max_new_tokens=6, do_sample=False,
                                 pad_token_id=tok.eos_token_id)
        text = tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True).strip()
        rows.append({"id": c["id"], "mode": c["mode"],
                     "pred": bool(re.match(r"^\s*是", text)),
                     "want": c["mode"] == "supersede", "raw": text[:12]})

    print(f"{'case':5} {'mode':12} {'pred':6} {'want':6} {'ok'}")
    tp = tn = 0
    for r in rows:
        ok = r["pred"] == r["want"]
        tp += int(ok and r["want"])
        tn += int(ok and not r["want"])
        print(f"{r['id']:5} {r['mode']:12} {str(r['pred']):6} {str(r['want']):6} "
              f"{'✓' if ok else '✗'}  {r['raw']!r}")

    npos = sum(1 for r in rows if r["want"])
    nneg = len(rows) - npos
    print(f"\nTPR {tp}/{npos}  TNR {tn}/{nneg}  平衡 {(tp/npos + tn/nneg)/2:.3f}")
    print("错判:", [r["id"] for r in rows if r["pred"] != r["want"]] or "无")


if __name__ == "__main__":
    main()