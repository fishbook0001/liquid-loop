"""训练意图线性头并评估，权重落到 live/head.npz。

【2026-12-15 冻结 · 当前不可运行，勿直接执行】

特征源已随语义判据下线而消失，本脚本有两个硬断点：

1. 第 41 行 `X = np.stack([m.embed(r["text"]).numpy() ...])`。
   `embed()` 属于已删除的 bge-small 判据；现行 `matcher.StructuralMatcher` 是字面骨架
   Dice，刻意不提供 `embed()`——向量是这套设计的对立面，所以这里必抛 AttributeError。
2. `live/head.npz`（42KB，2026-12-12）是在 bge 的 512 维句向量上训出来的。
   特征源消失后，这份权重没有可接的输入，不能当作「现有资产」直接复用。

要重启这条线，前提是先定义一种零依赖、确定性的定长特征（例如骨架 bigram 的哈希桶计数），
再用它重训，并且必须重跑留出集评估——旧口径的 72.0% 与 2.34 平均集合大小属于
废特征空间，不能拿来当新数字。

只做三件事：5 折评估、全量训练、存盘。评估口径与 conformal_check.py 一致，
两者可以互相校验。

用法（恢复特征源之后）：
  PYTHONPATH=. python3 experiments/intent_engine/train_head.py
"""

from __future__ import annotations

import json
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.intent_engine import head  # noqa: E402
from liquid_loop.intent.conformal import calibrate, decide, predict_set  # noqa: E402
from liquid_loop.intent.context import _MATCHER_POOL  # noqa: E402
from liquid_loop.intent.userintent import ALL  # noqa: E402

LABELS = Path(__file__).parent / "live/intent_labels.jsonl"
OUT = Path(__file__).parent / "live/head.npz"


def load():
    rows = [json.loads(l) for l in open(LABELS, encoding="utf-8")]
    return [r for r in rows if "label" in r]


def main():
    rows = load()
    classes = [c.value for c in ALL]
    m = _MATCHER_POOL.get()

    X = np.stack([m.embed(r["text"]).numpy() for r in rows])
    yi = np.array([classes.index(r["label"]) for r in rows])
    n = len(rows)
    print(f"样本 {n}｜分布 {Counter(r['label'] for r in rows).most_common()}")

    idx = list(range(n))
    random.seed(0)
    random.shuffle(idx)
    folds = [idx[i::5] for i in range(5)]

    P = np.zeros((n, len(classes)))
    for k in range(5):
        te = sorted(folds[k])
        tr = [i for i in idx if i not in set(te)]
        W, b = head.fit(X[tr], yi[tr], len(classes))
        P[te] = head.softmax(X[te] @ W + b)

    acc = (P.argmax(1) == yi).mean()
    print(f"5 折准确率 {acc:.3f}")

    probs = [dict(zip(classes, P[i])) for i in range(n)]
    for alpha in (0.10, 0.20):
        cov, sizes, acts = 0, [], Counter()
        for k in range(5):
            te = set(folds[k])
            q = calibrate([(probs[i], rows[i]["label"]) for i in idx if i not in te],
                          alpha=alpha)
            for i in sorted(te):
                s = predict_set(probs[i], q)
                cov += rows[i]["label"] in s
                sizes.append(len(s))
                acts[decide(s)] += 1
        print(f"  alpha={alpha:.2f} 覆盖={cov/n:.3f} 集合={sum(sizes)/n:.2f} {dict(acts)}")

    W, b = head.fit(X, yi, len(classes))
    head.save(OUT, W, b, classes)
    print(f"权重已写 {OUT}")


if __name__ == "__main__":
    main()