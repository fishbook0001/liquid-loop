"""零样本：用外挂盘上的 qwen3-0.6b 取 hidden state 当句向量，测 18 case 可分性。

不训练、不微调。权重全部来自本机 /Volumes/Fishbook/models，不下载任何东西。
取最后一层 hidden state 做 mask 平均池化，L2 归一后算余弦。
"""

from __future__ import annotations

import json
from pathlib import Path

import torch
import torch.nn.functional as F
from transformers import AutoModelForCausalLM, AutoTokenizer

MPATH = "/Volumes/Fishbook/models/agent-jev/qwen3-0.6b"
CASES = Path("/Volumes/Fishbook/液环/liquidloop-core/experiments/rule_supersession/cases.json")
DEV = "mps" if torch.backends.mps.is_available() else "cpu"


def load():
    tok = AutoTokenizer.from_pretrained(MPATH)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    model = AutoModelForCausalLM.from_pretrained(MPATH, torch_dtype=torch.float16).to(DEV).eval()
    return tok, model


@torch.no_grad()
def embed(texts, tok, model, bs=16, max_len=160):
    out = []
    for i in range(0, len(texts), bs):
        chunk = texts[i:i + bs]
        b = tok(chunk, padding=True, truncation=True, max_length=max_len, return_tensors="pt").to(DEV)
        h = model(**b, output_hidden_states=True).hidden_states[-1].float()
        m = b["attention_mask"].unsqueeze(-1).float()
        v = (h * m).sum(1) / m.sum(1).clamp(min=1e-6)
        out.append(F.normalize(v, dim=-1).cpu())
    return torch.cat(out)


def best_threshold(pos, neg):
    best = (0.0, None)
    for t in sorted(set(pos + neg)):
        tpr = sum(1 for v in pos if v >= t) / len(pos)
        tnr = sum(1 for v in neg if v < t) / len(neg)
        s = (tpr + tnr) / 2
        if s > best[0]:
            best = (s, t)
    return best


def main():
    raw = json.loads(CASES.read_text(encoding="utf-8"))
    cases = raw["cases"] if isinstance(raw, dict) and "cases" in raw else raw

    pairs = []
    for c in cases:
        es = c["entries"]
        pairs.append((c["id"], c["mode"], es[-2]["content"], es[-1]["content"]))

    tok, model = load()
    texts = [t for _, _, a, b in pairs for t in (a, b)]
    V = embed(texts, tok, model)

    rows = []
    for i, (cid, mode, a, b) in enumerate(pairs):
        sim = float((V[2 * i] * V[2 * i + 1]).sum())
        rows.append({"id": cid, "mode": mode, "sim": round(sim, 4)})

    print(f"{'case':5} {'mode':12} {'cos':>7}")
    for r in sorted(rows, key=lambda x: x["sim"]):
        tag = "  ← 留出" if r["id"] == "C16" else ""
        print(f"{r['id']:5} {r['mode']:12} {r['sim']:7.4f}{tag}")

    pos = [r["sim"] for r in rows if r["mode"] == "supersede"]
    neg = [r["sim"] for r in rows if r["mode"] != "supersede"]
    acc, thr = best_threshold(pos, neg)
    print(f"\n最佳阈值 {thr} → 平衡准确率 {acc:.3f}")
    print(f"supersede[{min(pos):.3f},{max(pos):.3f}]  其他[{min(neg):.3f},{max(neg):.3f}]")

    c16 = next(r["sim"] for r in rows if r["id"] == "C16")
    c4 = next(r["sim"] for r in rows if r["id"] == "C4")
    c15 = next(r["sim"] for r in rows if r["id"] == "C15")
    print(f"\nC16={c16:.4f} vs C4={c4:.4f} C15={c15:.4f} → "
          f"{'可分' if c16 > max(c4, c15) else '不可分'}")


if __name__ == "__main__":
    main()