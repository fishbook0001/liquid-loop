"""专用中文 embedding 模型评估：bge-small-zh-v1.5。

bge 系列约定用 [CLS] 向量做句表示（不是 mean pooling），这里两种都算一遍，
取对区分更有效的那种，避免把「用错池化」误判成「模型不行」。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import torch
import torch.nn.functional as F
from transformers import AutoModel, AutoTokenizer

CASES = Path("/Volumes/Fishbook/液环/liquidloop-core/experiments/rule_supersession/cases.json")
DEV = "mps" if torch.backends.mps.is_available() else "cpu"


def best_threshold(pos, neg):
    best = (0.0, None)
    for t in sorted(set(pos + neg)):
        tpr = sum(1 for v in pos if v >= t) / len(pos)
        tnr = sum(1 for v in neg if v < t) / len(neg)
        s = (tpr + tnr) / 2
        if s > best[0]:
            best = (s, t)
    return best


@torch.no_grad()
def embed(model, tok, texts, pooling="cls", bs=16, max_len=128):
    out = []
    for i in range(0, len(texts), bs):
        b = tok(texts[i:i + bs], padding=True, truncation=True,
                max_length=max_len, return_tensors="pt").to(DEV)
        h = model(**b).last_hidden_state.float()
        if pooling == "cls":
            v = h[:, 0]
        else:
            m = b["attention_mask"].unsqueeze(-1).float()
            v = (h * m).sum(1) / m.sum(1).clamp(min=1e-6)
        out.append(F.normalize(v, dim=-1).cpu())
    return torch.cat(out)


def run(mpath, pooling):
    tok = AutoTokenizer.from_pretrained(mpath)
    model = AutoModel.from_pretrained(mpath).to(DEV).eval()

    raw = json.loads(CASES.read_text(encoding="utf-8"))
    cases = raw["cases"] if isinstance(raw, dict) and "cases" in raw else raw
    pairs = [(c["id"], c["mode"], c["entries"][-2]["content"], c["entries"][-1]["content"])
             for c in cases]

    V = embed(model, tok, [t for _, _, a, b in pairs for t in (a, b)], pooling=pooling)
    rows = []
    for i, (cid, mode, _, _) in enumerate(pairs):
        rows.append({"id": cid, "mode": mode, "sim": round(float((V[2 * i] * V[2 * i + 1]).sum()), 4)})

    pos = [r["sim"] for r in rows if r["mode"] == "supersede"]
    neg = [r["sim"] for r in rows if r["mode"] != "supersede"]
    acc, thr = best_threshold(pos, neg)
    get = {r["id"]: r["sim"] for r in rows}

    print(f"\n===== {Path(mpath).name} / {pooling} pooling =====")
    for r in sorted(rows, key=lambda x: x["sim"]):
        print(f"{r['id']:5} {r['mode']:12} {r['sim']:7.4f}")
    print(f"最佳阈值 {thr} → 平衡准确率 {acc:.3f}")
    print(f"C16={get['C16']:.4f}  C4={get['C4']:.4f}  C15={get['C15']:.4f} → "
          f"{'可分' if get['C16'] > max(get['C4'], get['C15']) else '不可分'}")
    return acc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="/Volumes/Fishbook/models/bge-small-zh-v1.5")
    a = ap.parse_args()
    for pooling in ("cls", "mean"):
        try:
            run(a.model, pooling)
        except Exception as e:
            print(f"{pooling} 失败: {e}")


if __name__ == "__main__":
    main()