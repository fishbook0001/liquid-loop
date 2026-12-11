"""从液环真实文档里挖「同一规则的不同措辞」。

判据：bge 余弦高（语义近）但字符 Jaccard 低（措辞远）。这正是 C16 那一类，
也是合成数据永远造不出来的东西 —— 因为它是人真的在两种场合各写了一遍。

输出 pairs_real.jsonl，供后续人工确认与训练。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import torch
import torch.nn.functional as F
from transformers import AutoModel, AutoTokenizer

ROOT = Path("/Volumes/Fishbook/液环")
MPATH = "/Volumes/Fishbook/models/bge-small-zh-v1.5"
OUT = Path("/Volumes/Fishbook/液环/liquidloop-core/experiments/intent_engine/pairs_real.jsonl")
# 干净版：剔除表格行、加粗、行内代码、引用块。这些是排版差异不是措辞改写，
# 混进来会把「语义能力」的指标抬虚（62 对里有不少是同一句在不同 Markdown 容器里）。
OUT_CLEAN = Path("/Volumes/Fishbook/液环/liquidloop-core/experiments/intent_engine/pairs_real_clean.jsonl")
_NOISE = set("|*`_#>││─┌┐└┘├┤")
_CODE_MARKS = ('"""', '"principle"', '": ', '":{"', '":"', '```')


def is_clean(s: str) -> bool:
    if any(ch in s for ch in _NOISE):
        return False
    if any(m in s for m in _CODE_MARKS):
        return False
    if s.startswith("http"):
        return False
    # 列表项编号与中文标点混杂的行，多是目录或摘要残片
    return not (s[:3].strip().rstrip(".").isdigit() and len(s) < 20)
DEV = "mps" if torch.backends.mps.is_available() else "cpu"
PAT = re.compile(r"[^。！？\n]*(必须|禁止|不得|不允许|应当|应该|一律|统一|只允许|严禁)[^。！？\n]*[。！？]?")


def harvest():
    seen, sents = set(), []
    for p in ROOT.rglob("*.md"):
        if ".git" in p.parts or "node_modules" in p.parts:
            continue
        try:
            t = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for m in PAT.finditer(t):
            s = m.group(0).strip().lstrip("-*# ").strip()
            if 12 <= len(s) <= 80 and s not in seen:
                seen.add(s)
                sents.append(s)
    return sents


def jac(a, b):
    A, B = set(a), set(b)
    return len(A & B) / len(A | B) if A | B else 0.0


@torch.no_grad()
def encode(texts, tok, model, bs=64):
    out = []
    for i in range(0, len(texts), bs):
        b = tok(texts[i:i + bs], padding=True, truncation=True,
                max_length=96, return_tensors="pt").to(DEV)
        h = model(**b).last_hidden_state.float()[:, 0]
        out.append(F.normalize(h, dim=-1).cpu())
    return torch.cat(out)


def main():
    sents = harvest()
    print(f"规则句 {len(sents)} 条")

    tok = AutoTokenizer.from_pretrained(MPATH)
    model = AutoModel.from_pretrained(MPATH).to(DEV).eval()
    V = encode(sents, tok, model)
    print(f"编码完成 {tuple(V.shape)}")

    S = V @ V.T
    rows = []
    n = len(sents)
    for i in range(n):
        for j in range(i + 1, n):
            sim = float(S[i, j])
            if sim < 0.86:
                continue
            jv = jac(sents[i], sents[j])
            if jv > 0.62:      # 措辞太像，属于复制粘贴，不算改写
                continue
            if abs(len(sents[i]) - len(sents[j])) > 24:
                continue
            clean = is_clean(sents[i]) and is_clean(sents[j])
            rows.append({"a": sents[i], "b": sents[j],
                         "cos": round(sim, 4), "jac": round(jv, 4), "clean": clean})

    rows.sort(key=lambda r: (-(r["cos"] - r["jac"])))
    with OUT.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with OUT_CLEAN.open("w", encoding="utf-8") as f:
        for r in rows:
            if r["clean"]:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    nclean = sum(1 for r in rows if r["clean"])
    print(f"语义近+措辞远 配对 {len(rows)} 条，其中纯自然语言 {nclean} 条 → {OUT_CLEAN.name}")
    for r in rows[:12]:
        print(f"\ncos={r['cos']} jac={r['jac']}\n  A: {r['a']}\n  B: {r['b']}")


if __name__ == "__main__":
    main()