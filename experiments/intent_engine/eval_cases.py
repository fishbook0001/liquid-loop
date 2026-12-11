"""held-out 评估：模型相似度 vs 字面 Jaccard，看能否分开 supersede 与 dual。

C16 全程不参与训练，是唯一有意义的留出样本；其余 17 个 case 只用于看整体分布。
"""

from __future__ import annotations

import json
from itertools import combinations
from pathlib import Path

import torch

from train import Encoder, encode

HERE = Path(__file__).parent
CASES = Path("/Volumes/Fishbook/液环/liquidloop-core/experiments/rule_supersession/cases.json")
CKPT = HERE / "encoder_synth.pt"


def jac(a: str, b: str) -> float:
    A, B = set(a), set(b)
    return len(A & B) / len(A | B) if A | B else 0.0


def best_threshold(pos, neg):
    """在候选阈值上最大化 (TPR + TNR)/2。"""
    cands = sorted({v for v in pos + neg})
    best = (0.0, None)
    for t in cands:
        tpr = sum(1 for v in pos if v >= t) / len(pos)
        tnr = sum(1 for v in neg if v < t) / len(neg)
        s = (tpr + tnr) / 2
        if s > best[0]:
            best = (s, t)
    return best


def main() -> None:
    ck = torch.load(CKPT, map_location="cpu")
    model = Encoder(len(ck["vocab"]) + 1, ck["dim"])
    model.load_state_dict(ck["state"])
    model.eval()
    vocab = ck["vocab"]

    raw = json.loads(CASES.read_text(encoding="utf-8"))
    cases = raw["cases"] if isinstance(raw, dict) and "cases" in raw else raw

    rows = []
    for c in cases:
        es = c["entries"]
        old, new = es[-2]["content"], es[-1]["content"]
        with torch.no_grad():
            v = model(encode([old, new], vocab)).mean(0, keepdim=True)
            # 单条前向，取两两余弦
            vecs = model(encode([old, new], vocab))
            sim = float((vecs[0] * vecs[1]).sum())
        rows.append({"id": c["id"], "mode": c["mode"], "model": round(sim, 4), "jac": round(jac(old, new), 4)})

    pos = [r["model"] for r in rows if r["mode"] == "supersede"]
    neg = [r["model"] for r in rows if r["mode"] != "supersede"]
    acc, thr = best_threshold(pos, neg)

    print(f"{'case':5} {'mode':12} {'model':>7} {'jac':>7}")
    for r in sorted(rows, key=lambda x: x["model"]):
        tag = "  ← 留出" if r["id"] == "C16" else ""
        print(f"{r['id']:5} {r['mode']:12} {r['model']:7.4f} {r['jac']:7.4f}{tag}")

    print(f"\n模型最佳阈值 {thr} → 平衡准确率 {acc:.3f}")
    jacc, jthr = best_threshold([r["jac"] for r in rows if r["mode"] == "supersede"],
                                [r["jac"] for r in rows if r["mode"] != "supersede"])
    print(f"Jaccard 最佳阈值 {jthr} → 平衡准确率 {jacc:.3f}")
    sp, sn = sorted(pos), sorted(neg)
    print(f"模型分布 supersede[{sp[0]:.3f},{sp[-1]:.3f}] 其他[{sn[0]:.3f},{sn[-1]:.3f}]")


if __name__ == "__main__":
    main()