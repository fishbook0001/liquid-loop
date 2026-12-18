"""效用感知三档交付门控：把「值不值得打断用户」收敛为可复现算式。

## 输入 / 输出槽位
- 输入：价值、成本等结构化事实；输出动作 push / queue / store / drop。

## 现行判定条件
- PushScore = clip(Value - Cost + 50, 0, 100)；``>=70`` push；``>=40`` queue（同窗口仅一条）；
  ``<40`` store；重复 / 同主题冷却 / 单主题超限 → drop。
- 纯函数、零外部依赖。

## 历史与边界依据
- 蒸馏 ProAct / 军师 #04 candidate03。
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Literal

PUSH_THRESHOLD = 70
QUEUE_THRESHOLD = 40
DEFAULT_MAX_ACTIVE_PER_TOPIC = 1

Action = Literal["push", "queue", "store", "drop"]


@dataclass(frozen=True)
class DeliveryDecision:
    """交付门决策：动作、评分与原因。"""
    action: Action
    score: float
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


def push_score(value: float, cost: float) -> float:
    """Value/Cost 为 0–100 的主观分；返回 0–100 的净效用分。"""
    return max(0.0, min(100.0, float(value) - float(cost) + 50.0))


def decide(
    value: float,
    cost: float,
    *,
    is_user_online: bool = True,
    active_dedupe: bool = False,
    topic_on_cooldown: bool = False,
    active_items_per_topic: int = 0,
    max_active_items_per_topic: int = DEFAULT_MAX_ACTIVE_PER_TOPIC,
) -> DeliveryDecision:
    """单条产物的交付决策；不做跨条目的「同窗口只推一条」排序。"""
    if active_dedupe or topic_on_cooldown:
        return DeliveryDecision("drop", 0.0, "duplicate_or_cooldown")
    if active_items_per_topic >= max_active_items_per_topic:
        return DeliveryDecision("drop", 0.0, "topic_capacity_exceeded")

    score = push_score(value, cost)

    if not is_user_online:
        if score >= QUEUE_THRESHOLD:
            return DeliveryDecision("queue", score, "offline_queue")
        return DeliveryDecision("store", score, "offline_store")

    if score >= PUSH_THRESHOLD:
        return DeliveryDecision("push", score, "push_threshold_met")
    if score >= QUEUE_THRESHOLD:
        return DeliveryDecision("queue", score, "queue_threshold_met")
    return DeliveryDecision("store", score, "below_queue_threshold")


class DeliveryWindow:
    """一个空闲窗口内的交付仲裁：最多一条 push，其余降级为 queue。

    窗口是短生命周期对象；跨窗口的冷却/去重由调用方状态提供。
    """

    def __init__(self) -> None:
        self._pushed = False

    @property
    def pushed(self) -> bool:
        return self._pushed

    def offer(self, **kwargs) -> DeliveryDecision:
        decision = decide(**kwargs)
        if decision.action == "push" and self._pushed:
            return DeliveryDecision("queue", decision.score, "window_push_budget_exhausted")
        if decision.action == "push":
            self._pushed = True
        return decision

    def reset(self) -> None:
        self._pushed = False
