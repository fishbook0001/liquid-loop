"""保形预测集：把「有多不确定」变成带覆盖率保证的候选集。

## 输入 / 输出槽位
- ``calibrate(samples, alpha)``：``samples = [(probs_dict, y)]``，输出 qhat 阈值。
- ``predict_set(probs, qhat)``：输出候选标签集合；空集 → 追问澄清。

## 现行判定条件
- 覆盖率保证：``P(真实意图 ∈ 预测集合) >= 1 - alpha``，有限样本下分布无关成立；
  这是数学保证，不是「调阈值调到看起来还行」。
- 与现有做法区别：当前 ``weak`` 按 kind 硬判（self_zh 一律弱）；保形给可验证覆盖率，代价是需要校准集。

## 历史与边界依据
- 来源：Conformal Intent Classification and Clarification (CICC), Findings of NAACL 2024。
- 前提限制：保证要求校准集与使用输入可交换（exchangeable）；对话轮次话题成簇、不满足可交换性，
  覆盖率在「随机抽轮次」口径下成立，流式使用偏乐观；``coverage_note`` 会带出该限制，不掩饰。

用法：
    qhat = calibrate(samples, alpha=0.1)          # samples: [(probs_dict, y)]
    s    = predict_set(probs, qhat)                # -> ('execute', 'meta')
    if len(s) == 0: 追问澄清
    elif len(s) == 1: 直接执行
    else: 追问
"""

from __future__ import annotations

import math


def nonconformity(probs: dict, y: str) -> float:
    """marginal 口径：真类概率越高，非一致性越低。"""
    return 1.0 - float(probs.get(y, 0.0))


def aps_scores(probs: dict, y: str) -> float:
    """adaptive 口径（Romano et al. 2020）：按概率从高到低累加，返回覆盖到
    真类时的累计概率。集合大小会随输入难度变化，代价是平均集合更大。
    """
    items = sorted(probs.items(), key=lambda kv: -kv[1])
    acc = 0.0
    for k, p in items:
        acc += float(p)
        if k == y:
            return acc
    return 1.0


def calibrate(samples: list, alpha: float = 0.1, adaptive: bool = False) -> float:
    """计算分位数 qhat。samples 是 [(probs, true_label), ...]。

    qhat 的含义：非一致性分数超过它的类别被排除，剩下的集合以 1-alpha 的
    概率包含真类。
    """
    if not samples:
        raise ValueError("校准集不能为空")
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha 必须在 (0,1)")

    f = aps_scores if adaptive else nonconformity
    scores = sorted(f(p, y) for p, y in samples)
    n = len(scores)

    # 标准 split conformal 分位：向上取到 ceil((n+1)(1-alpha)) 位。
    # n 太小时这个位置会超出数组，此时 qhat = +inf，意味着集合退化成全集
    # ——这在统计上是正确的（样本不足就不该给承诺），不是 bug。
    k = math.ceil((n + 1) * (1 - alpha))
    if k > n:
        return math.inf
    return scores[k - 1]


def predict_set(probs: dict, qhat: float, adaptive: bool = False) -> tuple:
    """按 qhat 生成预测集合。返回按概率降序的元组。"""
    if math.isinf(qhat):
        return tuple(k for k, _ in sorted(probs.items(), key=lambda kv: -kv[1]))

    if not adaptive:
        keep = [(k, p) for k, p in probs.items() if nonconformity(probs, k) <= qhat]
        return tuple(k for k, _ in sorted(keep, key=lambda kv: -kv[1]))

    items = sorted(probs.items(), key=lambda kv: -kv[1])
    acc, out = 0.0, []
    for k, p in items:
        acc += float(p)
        out.append(k)
        if acc >= qhat:
            break
    return tuple(out)


def decide(pred_set: tuple, max_ask: int = 4) -> str:
    """把集合翻成动作。这是 CICC 里最实用的一段。

    empty  → 追问（无候选时先向用户澄清，不静默拒识，也不硬猜）
    single → 直接执行
    few    → 追问（集合太大时追问成本高于价值，也按拒识处理）
    """
    if not pred_set:
        return "ask"
    if len(pred_set) == 1:
        return "act"
    if len(pred_set) <= max_ask:
        return "ask"
    return "reject"


def coverage_note() -> str:
    """返回覆盖率口径说明文本。"""
    return (
        "覆盖率在「随机抽轮次」口径下成立；对话相邻轮次高度相关，"
        "流式使用时实际覆盖率会低于名义值。"
    )


def decide_with_note(pred_set: tuple, max_ask: int = 4) -> dict:
    """动作决策 + 前提声明一起进决策记录，避免调用方漏掉可交换性前提。

    返回 ``{"action": decide(...), "note": coverage_note()}``；
    :func:`decide` 的纯字符串形状保持不变，旧调用方零改动。
    """
    return {"action": decide(pred_set, max_ask), "note": coverage_note()}