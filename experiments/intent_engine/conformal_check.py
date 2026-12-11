"""保形分类在真实语料上的可行性验证。

要回答三个问题：
  1. 名义 1-alpha 的覆盖率，实测能不能达到
  2. 达到覆盖率要付出多大的集合（集合越大越没用）
  3. 有多少比例可以直接执行，多少要追问，多少该拒识

口径说明（必须一起看）：
  - 标注由模型单句判断，未经人工复核。这个数字的绝对可信度受限于标注质量。
  - 118 条里 execute 40 / source 29，而 expand 3 / meta 2 / reset 0。
    小类的分位数没有任何统计意义，脚本会单独标出来，不参与总体结论。
  - 5 折交叉验证，每折 20% 做测试。样本这么少，单次 split 的结果波动太大。

用法：
  PYTHONPATH=. python3 experiments/intent_engine/conformal_check.py
"""

from __future__ import annotations

import json
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from liquid_loop.intent.conformal import (  # noqa: E402
    calibrate,
    coverage_note,
    decide,
    predict_set,
)
from liquid_loop.intent.userintent import classify  # noqa: E402

LABELS = Path(__file__).parent / "live/intent_labels.jsonl"
MIN_CLASS = 10  # 少于这个数的类，分位数不可信


def load():
    rows = []
    with open(LABELS, encoding="utf-8") as f:
        for line in f:
            o = json.loads(line)
            if "label" in o:
                rows.append(o)
    return rows


def main():
    rows = load()
    texts = [r["text"] for r in rows]
    ys = [r["label"] for r in rows]
    n = len(rows)

    print(f"样本 {n} 条｜类别分布 {Counter(ys).most_common()}")
    small = [k for k, v in Counter(ys).items() if v < MIN_CLASS]
    print(f"样本 <{MIN_CLASS} 的类（分位数不可信）：{small}")

    probs = [classify(t) for t in texts]
    acc = sum(max(p, key=p.get) == y for p, y in zip(probs, ys)) / n
    print(f"\nargmax 单点准确率：{acc:.3f}（基线，无任何拒识）")

    idx = list(range(n))
    random.seed(0)
    random.shuffle(idx)
    folds = [idx[i::5] for i in range(5)]

    for alpha in (0.10, 0.20, 0.30):
        cov = 0
        sizes = []
        acts = Counter()
        for k in range(5):
            test = set(folds[k])
            calib = [(probs[i], ys[i]) for i in idx if i not in test]
            qhat = calibrate(calib, alpha=alpha)

            for i in sorted(test):
                s = predict_set(probs[i], qhat)
                cov += 1 if ys[i] in s else 0
                sizes.append(len(s))
                acts[decide(s)] += 1

        total = sum(sizes)
        print(
            f"\nalpha={alpha:.2f} 名义覆盖率={1-alpha:.0%}｜实测={cov/n:.3f}"
            f"｜平均集合 {total/n:.2f}｜动作 {dict(acts)}"
        )

    # 小类单独看：它们的候选集是否至少包含自己
    print("\n小类逐条（预测集是否含真标签）：")
    qhat_all = calibrate([(probs[i], ys[i]) for i in idx], alpha=0.10)
    for i in sorted(range(n), key=lambda x: ys[x]):
        if ys[i] in small:
            s = predict_set(probs[i], qhat_all)
            print(f"  [{ys[i]:<8}] {texts[i][:30]:<32} 集合={s[:4]}")

    print(f"\n{coverage_note()}")
    print("标注为模型单句判断，未经人工复核——绝对数值不可外推。")


if __name__ == "__main__":
    main()