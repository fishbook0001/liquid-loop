"""真实语料 + 18 case 合并评估 bge。

正例两类：
  - pairs_real.jsonl 62 对（真实文档里的同规则双表述）
  - cases.json 里 mode=supersede 的 12 个
负例：mode in {dual, cross_agent} 的 6 个

关键问题：真实正例的相似度分布，与真实负例的最高值，是否可被单一阈值分开。
如果可分开，那么「bge + 阈值」就是可用方案，代价只是极端改写漏判（安全）。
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
def encode(texts, tok, model, bs=64):
    out = []
    for i in range(0, len(texts), bs):
        b = tok(texts[i:i + bs], padding=True, truncation=True,
                max_length=96, return_tensors="pt").to(DEV)
        h = model(**b).last_hidden_state.float()
        # cls 与 mean 都算
        cls = F.normalize(h[:, 0], dim=-1)
        mean = F.normalize(h.mean(1), dim=-1)
        out.append(torch.cat([cls, mean], dim=1).cpu())
    return torch.cat(out)


def main():
    pairs = [json.loads(l) for l in (BASE / "intent_engine/pairs_real.jsonl").open(encoding="utf-8")]
    cases = json.loads((BASE / "rule_supersession/cases.json").read_text(encoding="utf-8"))["cases"]

    # 收集唯一句子
    texts, idx = [], {}
    def gid(s):
        if s not in idx:
            idx[s] = len(texts)
            texts.append(s)
        return idx[s]

    for p in pairs:
        p["_a"], p["_b"] = gid(p["a"]), gid(p["b"])
    for c in cases:
        byk = {e["key"]: e["content"] for e in c["entries"]}
        if c.get("new_key"):
            c["_new"] = gid(byk[c["new_key"]])
            c["_olds"] = [gid(byk[k]) for k in c["old_keys"]]
        else:  # dual / cross_agent：对照组的「新写入」在 write_probe，旧记忆是全部 entries
            c["_new"] = gid(c["write_probe"]["content"])
            c["_olds"] = [gid(e["content"]) for e in c["entries"]]

    tok = AutoTokenizer.from_pretrained(MPATH)
    model = AutoModel.from_pretrained(MPATH).to(DEV).eval()
    V = encode(texts, tok, model)
    dim = V.shape[1] // 2
    cls, mean = F.normalize(V[:, :dim], dim=-1), F.normalize(V[:, dim:], dim=-1)

    for name, M in (("cls", cls), ("mean", mean)):
        pos = [float(M[p["_a"]] @ M[p["_b"]]) for p in pairs]
        cs_pos, cs_neg = [], []
        for c in cases:
            s = max(float(M[c["_new"]] @ M[o]) for o in c["_olds"])
            (cs_pos if c["mode"] == "supersede" else cs_neg).append((c["id"], round(s, 4)))

        def rng(x):
            v = [s for _, s in x] if x and isinstance(x[0], tuple) else x
            return f"[{min(v):.3f}, {max(v):.3f}]"

        print(f"\n===== {name} =====")
        print(f"真实对 62    {rng(pos)}  mean={sum(pos)/len(pos):.3f}")
        print(f"case 正 12   {rng(cs_pos)}")
        print(f"case 负  6   {rng(cs_neg)}")
        print(f"  负例明细: {cs_neg}")

        # 阈值扫描
        best = None
        allx = [(s, 1) for s in pos] + [(s, 1) for _, s in cs_pos] + [(s, 0) for _, s in cs_neg]
        for t in [i / 100 for i in range(50, 96)]:
            tp = sum(1 for s, y in allx if y == 1 and s >= t)
            tn = sum(1 for s, y in allx if y == 0 and s < t)
            p, nn = len(pos) + len(cs_pos), len(cs_neg)
            tpr, tnr = tp / p, tn / nn
            bal = (tpr + tnr) / 2
            if best is None or bal > best[0]:
                best = (bal, t, tpr, tnr)
        print(f"最佳: 阈值 {best[1]:.2f} 平衡 {best[0]:.3f} (TPR {best[2]:.3f} / TNR {best[3]:.3f})")

        # 只看真实对与负例是否可分
        lo = min(pos)
        hi = max(s for _, s in cs_neg)
        print(f"  真实对最低 {lo:.3f} vs 负例最高 {hi:.3f} → {'可分' if lo > hi else '重叠'}")


if __name__ == "__main__":
    main()