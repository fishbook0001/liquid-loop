"""标注集代性检验：同一训练/评估流程，换一套标注，指标怎么变。

用法：
  cd /Volumes/Fishbook/液环/liquidloop-core
  PYTHONPATH=. /opt/homebrew/bin/python3 experiments/intent_engine/audit_20261212/labelnoise.py

回答的问题：`alpha=0.10 下 45.8% 可直接执行` 这个数字，是引擎的性质，还是
那 118 条标注的性质。做法是把同一套 head.fit + 5 折 + marginal 保形跑两遍，
唯一区别是标签来自原标注还是来自本次独立标注。

只读 live/，不写 live/，不动 head.npz。
"""

from __future__ import annotations

import collections
import json
import random
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from experiments.intent_engine import head  # noqa: E402
from liquid_loop.intent.conformal import calibrate, decide, predict_set  # noqa: E402
from liquid_loop.intent.context import _MATCHER_POOL  # noqa: E402
from liquid_loop.intent.userintent import ALL  # noqa: E402

HERE = Path(__file__).parent
CLASSES = [c.value for c in ALL]


def rows():
    out = []
    for line in open(ROOT / "experiments/intent_engine/live/intent_labels.jsonl", encoding="utf-8"):
        d = json.loads(line)
        if "label" in d:
            out.append(d)
    return out


def run(X, y, classidx_of, tag):
    n = len(y)
    idx = list(range(n))
    random.seed(0)
    random.shuffle(idx)
    folds = [idx[i::5] for i in range(5)]
    P = np.zeros((n, len(CLASSES)))
    for k in range(5):
        te = sorted(folds[k])
        tr = [i for i in idx if i not in set(te)]
        W, b = head.fit(X[tr], y[tr], len(CLASSES))
        P[te] = head.softmax(X[te] @ W + b)
    probs = [dict(zip(CLASSES, P[i])) for i in range(n)]
    cov, sizes, acts = 0, [], collections.Counter()
    for k in range(5):
        te = set(folds[k])
        q = calibrate([(probs[i], CLASSES[y[i]]) for i in idx if i not in te], alpha=0.10)
        for i in sorted(te):
            s = predict_set(probs[i], q)
            cov += CLASSES[y[i]] in s
            sizes.append(len(s))
            acts[decide(s)] += 1
    res = {
        "tag": tag,
        "acc_self": round(float((P.argmax(1) == y).mean()), 4),
        "coverage": round(cov / n, 4),
        "mean_set": round(float(np.mean(sizes)), 3),
        "act": round(acts["act"] / n, 4),
        "ask": round(acts["ask"] / n, 4),
        "reject": round(acts["reject"] / n, 4),
        "classidx": classidx_of,
    }
    return res


def main():
    rs = rows()
    mine = {json.loads(l)["i"]: json.loads(l)["label"]
            for l in open(HERE / "annotator_A.jsonl", encoding="utf-8") if l.strip()}
    m = _MATCHER_POOL.get()
    X = np.stack([m.embed(r["text"]).numpy() for r in rs])
    yo = np.array([CLASSES.index(r["label"]) for r in rs])
    ym = np.array([CLASSES.index(mine[r["i"]]) for r in rs])

    out = [run(X, yo, "orig", "train=orig"), run(X, ym, "mine", "train=mine")]
    (HERE / "labelnoise.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    for o in out:
        print(o)


if __name__ == "__main__":
    main()