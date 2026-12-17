"""线性分类头——bge 向量之上的十类 softmax（离线归档资产，位于 experiments/）。

生产包 `liquid_loop.intent` 与运行时路径无 importer；仅本目录冻结的离线脚本引用。
numpy 隔离在 optional `experiments` extra，生产依赖（click / pyyaml）不含它。
特征源（bge embed）已下线，本模块与其调用脚本均不可运行，归档仅为重启时对比口径。

为什么需要它：原型分类（每类取 exemplar 均值）在这批真实语料上 5 折只有
62.7%，配保形要 4.19 个候选才能达到 90% 覆盖，等于没用。换成在标注集上
训的线性头后 72.0%，同覆盖率下集合降到 2.34，近一半样本可以直接执行。

为什么不是生产默认：训练数据（118 条）是模型单句标注、未经人工复核。
把一个「自己教自己」的头设为默认，是把标注错误固化进系统。所以权重只在
experiments 里，生产路径继续走原型分类，等标注经过人工确认再切。

维度：bge-small-zh-v1.5 输出 512 维。这里不做降维——118 条样本上任何降维
都是过拟合的另一种写法。
"""

from __future__ import annotations

import numpy as np


def softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def fit(
    X: np.ndarray,
    yi: np.ndarray,
    n_class: int,
    C: float = 0.05,
    iters: int = 800,
    lr: float = 1.0,
) -> tuple:
    """带 L2 的 softmax 回归。全批量梯度下降，样本量这么小不需要 mini-batch。

    C=0.05 偏强正则：118 条训 512 维 10 类，不正则训练集能到 97.5%，
    那是纯记忆。
    """
    n, d = X.shape
    Y = np.eye(n_class)[yi]
    W = np.zeros((d, n_class))
    b = np.zeros(n_class)

    for _ in range(iters):
        p = softmax(X @ W + b)
        g = (p - Y) / n
        W -= lr * (X.T @ g + C * W / n)
        b -= lr * g.sum(axis=0)
    return W, b


def save(path, W: np.ndarray, b: np.ndarray, classes: list) -> None:
    np.savez(path, W=W, b=b, classes=np.array(classes))


def load(path):
    z = np.load(path, allow_pickle=False)
    return z["W"], z["b"], [str(c) for c in z["classes"]]


def probs(v: np.ndarray, W: np.ndarray, b: np.ndarray, classes: list) -> dict:
    p = softmax((np.asarray(v)[None, :] @ W + b))[0]
    return dict(zip(classes, (float(x) for x in p)))