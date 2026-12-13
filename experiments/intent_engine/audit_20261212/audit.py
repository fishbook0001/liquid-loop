"""独立标注一致性底账 —— 可复跑脚本。

用法：
  cd /Volumes/Fishbook/液环/liquidloop-core
  PYTHONPATH=. /opt/homebrew/bin/python3 experiments/intent_engine/audit_20261212/audit.py

只读，不写 live/ 下任何文件，不改 head.npz。
产出：
  kappa_summary.json   一致性汇总（po/kappa/CI/逐对混淆）
  ledger.tsv           逐条底账（我的标签、原标注、是否一致、我的理由）
  labelnoise.json      同一流程在「原标注 / 我的标注」两套标签下的指标对比
"""

from __future__ import annotations

import collections
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

CLASSES = ["execute", "continue", "confirm", "correct", "expand",
           "query", "discuss", "reset", "meta", "source"]
LIVE = ROOT / "experiments/intent_engine/live/intent_labels.jsonl"
MINE = Path(__file__).parent / "annotator_A.jsonl"


def load_orig():
    out = {}
    for line in open(LIVE, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        d = json.loads(line)
        if "label" in d:
            out[d["i"]] = d
    return out


def load_mine():
    return {r["i"]: r for r in
            (json.loads(l) for l in open(MINE, encoding="utf-8") if l.strip())}


def kappa(ids, A, O):
    a = [A[i]["label"] for i in ids]
    b = [O[i]["label"] for i in ids]
    n = len(ids)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = collections.Counter(a), collections.Counter(b)
    pe = sum(ca[c] * cb[c] for c in CLASSES) / n ** 2
    return po, ((po - pe) / (1 - pe) if pe < 1 else float("nan"))


def main():
    O, A = load_orig(), load_mine()
    assert set(O) == set(A), "索引不对齐"
    ids = sorted(O)
    n = len(ids)
    po, k = kappa(ids, A, O)

    random.seed(7)
    bs = []
    for _ in range(5000):
        s = [random.choice(ids) for _ in ids]
        try:
            bs.append(kappa(s, A, O)[1])
        except Exception:
            pass
    bs.sort()

    pairs = collections.Counter()
    for i in ids:
        if A[i]["label"] != O[i]["label"]:
            pairs["~".join(sorted((A[i]["label"], O[i]["label"])))] += 1

    per_class = {}
    for c in CLASSES:
        m = sum(1 for i in ids if A[i]["label"] == c)
        o = sum(1 for i in ids if O[i]["label"] == c)
        ag = sum(1 for i in ids if A[i]["label"] == c and O[i]["label"] == c)
        per_class[c] = {"mine": m, "orig": o, "agree": ag,
                        "dice": (2 * ag / (m + o)) if (m + o) else None}

    leak = sorted(i for i in ids if O[i]["text"].strip() in _exemplars())
    summary = {
        "n": n,
        "po": round(po, 4),
        "kappa": round(k, 4),
        "kappa_ci95_bootstrap": [round(bs[int(.025 * len(bs))], 4),
                                 round(bs[int(.975 * len(bs))], 4)],
        "pabak": round(2 * po - 1, 4),
        "disagree_n": sum(pairs.values()),
        "pairs": dict(pairs.most_common()),
        "per_class": per_class,
        "exemplar_overlap_idx": leak,
        "exemplar_overlap_n": len(leak),
        "kappa_excl_exemplar": round(kappa([i for i in ids if i not in set(leak)], A, O)[1], 4),
        "kappa_excl_source": round(kappa([i for i in ids if O[i]["label"] != "source"], A, O)[1], 4),
        "dup_texts": {t: c for t, c in collections.Counter(
            O[i]["text"] for i in ids).items() if c > 1},
    }
    (Path(__file__).parent / "kappa_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    with open(Path(__file__).parent / "ledger.tsv", "w", encoding="utf-8") as f:
        f.write("i\tmine\torig\tagree\tconf\ttext\twhy\n")
        for i in ids:
            f.write("\t".join([
                str(i), A[i]["label"], O[i]["label"],
                "Y" if A[i]["label"] == O[i]["label"] else "N",
                A[i]["conf"], O[i]["text"].replace("\t", " "), A[i]["why"],
            ]) + "\n")

    print(json.dumps({k2: summary[k2] for k2 in
                      ("n", "po", "kappa", "kappa_ci95_bootstrap", "pabak",
                       "disagree_n", "exemplar_overlap_n",
                       "kappa_excl_exemplar", "kappa_excl_source")},
                     ensure_ascii=False, indent=2))
    print("pairs:", summary["pairs"])
    print("per_class:", json.dumps(per_class, ensure_ascii=False))


def _exemplars():
    from liquid_loop.intent.userintent import EXEMPLARS
    return {s for v in EXEMPLARS.values() for s in v}


if __name__ == "__main__":
    main()