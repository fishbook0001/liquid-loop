"""干净的 bge 评估：mean pooling 严格按 attention_mask 加权，单条编码避免 padding 污染。

同时输出 62 对真实样本与 18 个 case 的逐条分数，便于判断可分性与间隔宽度。
"""

from __future__ import annotations

import json
from pathlib import Path

import torch
import torch.nn.functional as F
from transformers import AutoModel, AutoTokenizer

MPATH = "/Volumes/Fishbook/models/bge-small-zh-v1.5"
BASE = Path("/Volumes/Fishbook/液环/liquidloop-core/experiments")
DEV = "mps" if torch.backends.mps.is_available() else "cpu"


@torch.no_grad()
def enc(texts, tok, model):
    h = model(**tok(texts, padding=True, truncation=True, max_length=96,
                    return_tensors="pt").to(DEV)).last_hidden_state.float()
    m = tok(texts, padding=True, truncation=True, max_length=96,
            return_tensors="pt")["attention_mask"].to(DEV).unsqueeze(-1)
    pooled = (h * m).sum(1) / m.sum(1)
    return F.normalize(pooled, dim=-1).cpu()


def main():
    pairs = [json.loads(l) for l in (BASE / "intent_engine/pairs_real.jsonl").open(encoding="utf-8")]
    cases = json.loads((BASE / "rule_supersession/cases.json").read_text(encoding="utf-8"))["cases"]

    tok = AutoTokenizer.from_pretrained(MPATH)
    model = AutoModel.from_pretrained(MPATH).to(DEV).eval()

    # 逐条单独编码，杜绝 batch padding 影响
    cache: dict[str, torch.Tensor] = {}
    def vec(s):
        if s not in cache:
            cache[s] = enc([s], tok, model)[0]
        return cache[s]

    real = [float(vec(p["a"]) @ vec(p["b"])) for p in pairs]

    detail = []
    for c in cases:
        byk = {e["key"]: e["content"] for e in c["entries"]}
        new = byk[c["new_key"]] if c.get("new_key") else c["write_probe"]["content"]
        olds = [byk[k] for k in c["old_keys"]] if c.get("new_key") else [e["content"] for e in c["entries"]]
        s = max(float(vec(new) @ vec(o)) for o in olds)
        detail.append((c["id"], c["mode"], s))

    pos = [s for _, m, s in detail if m == "supersede"]
    neg = [(i, s) for i, m, s in detail if m != "supersede"]

    print(f"真实对 62      [{min(real):.4f}, {max(real):.4f}] mean {sum(real)/len(real):.4f}")
    print(f"case 正 12     [{min(pos):.4f}, {max(pos):.4f}]")
    print(f"case 负 6      [{min(s for _, s in neg):.4f}, {max(s for _, s in neg):.4f}]")
    print("\n逐条：")
    for i, m, s in detail:
        print(f"  {i:4s} {m:11s} {s:.4f}")

    print(f"\n正例最低 = {min(min(pos), min(real)):.4f}（来自 {'真实对' if min(real) < min(pos) else 'case'}）")
    print(f"负例最高 = {max(s for _, s in neg):.4f}")
    gap = min(min(pos), min(real)) - max(s for _, s in neg)
    print(f"间隔 = {gap:+.4f} → {'可分' if gap > 0 else '重叠'}")

    # 阈值扫描（只看 18 case，与历史口径对齐）
    best = None
    for t in [i / 1000 for i in range(300, 999)]:
        tpr = sum(1 for s in pos if s >= t) / len(pos)
        tnr = sum(1 for _, s in neg if s < t) / len(neg)
        b = (tpr + tnr) / 2
        if best is None or b > best[0]:
            best = (b, t, tpr, tnr)
    print(f"\n18 case 最佳: 阈值 {best[1]:.3f} 平衡 {best[0]:.3f}  TPR {best[2]:.3f}  TNR {best[3]:.3f}")


if __name__ == "__main__":
    main()