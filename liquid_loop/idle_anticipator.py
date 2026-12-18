"""空闲算力预判候选生成：只产候选，不直接交付。

## 输入 / 输出槽位
- 输入：结构化事实（未完成目标、记忆缺口、下一步提示）；输出 :class:`Candidate` 列表。

## 现行判定条件
- ``MAX_CANDIDATES=3``、``MIN_CONFIDENCE=0.6``；不调用 LLM，不把猜测伪装成预判。
- 候选进入 DeliveryGate 后再决定 push / queue / store。

## 历史与边界依据
- 蒸馏 ProAct / 军师 #04 candidate01。
"""

from __future__ import annotations

from dataclasses import dataclass, asdict, field

MAX_CANDIDATES = 3
MIN_CONFIDENCE = 0.6


@dataclass(frozen=True)
class Candidate:
    """候选项：主题、取值、成本、来源、置信度与载荷。"""
    topic: str
    value: float
    cost: float
    source: str
    confidence: float
    payload: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def _norm(topic: str) -> str:
    return " ".join(str(topic).lower().split())


def generate_candidates(
    *,
    open_goals: list[dict] | None = None,
    memory_gaps: list[dict] | None = None,
    next_step_hint: str | None = None,
    max_candidates: int = MAX_CANDIDATES,
    min_confidence: float = MIN_CONFIDENCE,
) -> list[Candidate]:
    """从三类结构化来源生成去重后的候选，按 confidence 降序截断。"""
    out: list[Candidate] = []

    for goal in open_goals or []:
        topic = str(goal.get("topic") or goal.get("title") or "").strip()
        if not topic:
            continue
        out.append(Candidate(
            topic=topic,
            value=float(goal.get("value", 70.0)),
            cost=float(goal.get("cost", 10.0)),
            source="active_goal",
            confidence=float(goal.get("confidence", 0.8)),
            payload=dict(goal),
        ))

    for gap in memory_gaps or []:
        topic = str(gap.get("topic") or gap.get("query") or "").strip()
        if not topic:
            continue
        out.append(Candidate(
            topic=topic,
            value=float(gap.get("value", 55.0)),
            cost=float(gap.get("cost", 8.0)),
            source="memory_gap",
            confidence=float(gap.get("confidence", 0.7)),
            payload=dict(gap),
        ))

    if next_step_hint and str(next_step_hint).strip():
        topic = str(next_step_hint).strip()
        out.append(Candidate(
            topic=topic,
            value=55.0,
            cost=8.0,
            source="next_step_hint",
            confidence=0.65,
            payload={"hint": topic},
        ))

    seen: set[str] = set()
    deduped: list[Candidate] = []
    for c in out:
        key = _norm(c.topic)
        if not key or key in seen:
            continue
        if c.confidence < min_confidence:
            continue
        seen.add(key)
        deduped.append(c)

    deduped.sort(key=lambda c: (-c.confidence, -c.value, c.topic))
    return deduped[: max(0, int(max_candidates))]
