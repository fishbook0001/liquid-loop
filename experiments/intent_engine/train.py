"""字符级双塔：判断两种说法是否指向同一概念。

刻意做小：字符级嵌入 + 平均池化 + 一层投影。中文不需要分词，字符足够承载
「发布/上线」这类形态差异；模型容量不是瓶颈，特征与数据才是。

评估分 easy / hard 两档。hard 是字面有交集的负例 —— 只报总体准确率会掩盖
「模型其实只在比字面」这件事。

用法：python train.py [--epochs 3] [--dim 128]
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import torch
import torch.nn as nn
import torch.nn.functional as F

HERE = Path(__file__).parent
DATA = HERE / "pairs_synth.jsonl"
DEVICE = "mps" if torch.backends.mps.is_available() else "cpu"


def load():
    rows = [json.loads(l) for l in DATA.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [r for r in rows if r["split"] == "train"], [r for r in rows if r["split"] == "val"]


def build_vocab(rows, min_count=2):
    cnt = {}
    for r in rows:
        for ch in r["a"] + r["b"]:
            cnt[ch] = cnt.get(ch, 0) + 1
    chars = [c for c, n in cnt.items() if n >= min_count]
    return {c: i + 1 for i, c in enumerate(sorted(chars))}  # 0 = pad


def encode(texts, vocab, max_len=48):
    out = torch.zeros(len(texts), max_len, dtype=torch.long)
    for i, t in enumerate(texts):
        ids = [vocab[c] for c in t[:max_len] if c in vocab]
        out[i, :len(ids)] = torch.tensor(ids, dtype=torch.long)
    return out


class Encoder(nn.Module):
    def __init__(self, vocab_size, dim=128):
        super().__init__()
        self.emb = nn.Embedding(vocab_size, dim, padding_idx=0)
        self.proj = nn.Sequential(nn.Linear(dim, dim), nn.GELU(), nn.Linear(dim, dim))

    def forward(self, ids):
        mask = (ids != 0).unsqueeze(-1).float()
        v = self.emb(ids) * mask
        v = v.sum(1) / mask.sum(1).clamp(min=1.0)
        v = self.proj(v)
        return F.normalize(v, dim=-1)


def batches(rows, bs, rng):
    idx = list(range(len(rows)))
    rng.shuffle(idx)
    for i in range(0, len(idx), bs):
        chunk = [rows[j] for j in idx[i:i + bs]]
        yield chunk


@torch.no_grad()
def evaluate(model, rows, vocab, bs=512):
    model.eval()
    stats = {"all": [0, 0], "hard": [0, 0], "easy": [0, 0]}
    for i in range(0, len(rows), bs):
        chunk = rows[i:i + bs]
        a = encode([r["a"] for r in chunk], vocab).to(DEVICE)
        b = encode([r["b"] for r in chunk], vocab).to(DEVICE)
        sim = (model(a) * model(b)).sum(-1)
        pred = (sim > 0.5).float()
        for r, p in zip(chunk, pred.tolist()):
            ok = int(p == r["label"])
            stats["all"][0] += ok
            stats["all"][1] += 1
            k = "hard" if r["hard"] else "easy"
            stats[k][0] += ok
            stats[k][1] += 1
    return {k: (v[0] / v[1] if v[1] else 0.0, v[1]) for k, v in stats.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--dim", type=int, default=128)
    ap.add_argument("--bs", type=int, default=128)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--data", default=None)
    ap.add_argument("--out", default="encoder_synth.pt")
    args = ap.parse_args()

    global DATA
    if args.data:
        DATA = Path(args.data)
    torch.manual_seed(0)
    rng = random.Random(0)
    train, val = load()
    vocab = build_vocab(train)
    print(f"data={DATA.name} | device={DEVICE} | vocab={len(vocab)} | train={len(train)} val={len(val)} | 正例率 {sum(r['label'] for r in train)/len(train):.2f}")

    model = Encoder(len(vocab) + 1, args.dim).to(DEVICE)
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr)
    print(f"参数 {sum(p.numel() for p in model.parameters())/1e6:.2f}M")

    for ep in range(1, args.epochs + 1):
        model.train()
        total, n = 0.0, 0
        for chunk in batches(train, args.bs, rng):
            a = encode([r["a"] for r in chunk], vocab).to(DEVICE)
            b = encode([r["b"] for r in chunk], vocab).to(DEVICE)
            y = torch.tensor([float(r["label"]) for r in chunk], device=DEVICE)
            w = torch.tensor([2.0 if (r["hard"] and r["label"] == 0) else 1.0 for r in chunk],
                             device=DEVICE)
            sim = (model(a) * model(b)).sum(-1)
            loss = (F.binary_cross_entropy(sim.clamp(-1 + 1e-6, 1 - 1e-6), y, reduction="none") * w).mean()
            opt.zero_grad()
            loss.backward()
            opt.step()
            total += loss.item() * len(chunk)
            n += len(chunk)
        met = evaluate(model, val, vocab)
        print(f"ep{ep} loss={total/n:.4f} | val acc={met['all'][0]:.3f} "
              f"| easy={met['easy'][0]:.3f}({met['easy'][1]}) hard={met['hard'][0]:.3f}({met['hard'][1]})")

    torch.save({"state": model.state_dict(), "vocab": vocab, "dim": args.dim},
               HERE / args.out)
    print(f"已存 {args.out}")


if __name__ == "__main__":
    main()