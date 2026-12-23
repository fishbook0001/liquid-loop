"""认知层：把感知信号对齐到已有记忆，输出绑定与证据，不输出意图标签。

## 输入 / 输出槽位
- 输入：感知 ``Signals`` 与候选记忆列表（``Candidate.id`` / ``content``）。
- 输出 ``Binding``：``candidate_id``、``score``、``strong``、``norms``、``content``、
  ``evidence``（命中的强标识 / 规范词 / 内容字）。
- ``margin``：第一与第二候选绑定分差。

## 现行判定条件
- 分项相似度：``strong`` 强标识与数字用 Jaccard；``norms``、``content`` 用包含度。
- 综合分：``score = 0.45·norms + 0.35·strong + 0.20·content``。
- ``margin`` 过小（绑定分接近）→ 存在歧义，上层不做覆写这类破坏性动作。

## 历史与边界依据
- 单看一句话无法判断是否「换了说法讲同一件事」；放到已有记忆上，问题变成指向哪一条，
  指向关系由分项相似度与证据可复核。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .perception import Signals, perceive


@dataclass
class Candidate:
    """候选意图：id 与内容。"""
    id: str
    content: str


@dataclass
class Binding:
    """绑定记录：候选 id、评分、强弱、规范、内容与证据。"""
    candidate_id: str
    score: float
    strong: float          # 强标识（英文名、数字、路径）重合，权重最高
    norms: float           # 规范词重合：同一条规则的不同说法会在这里对齐
    content: float         # 内容字重合：字面改写会在这里塌陷
    evidence: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "id": self.candidate_id,
            "score": round(self.score, 3),
            "strong": round(self.strong, 3),
            "norms": round(self.norms, 3),
            "content": round(self.content, 3),
            "evidence": self.evidence,
        }


def _jac(a: frozenset, b: frozenset) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _contain(a: frozenset, b: frozenset) -> float:
    """包含度：小集合被大集合覆盖的比例。改写场景下比 jaccard 更稳。"""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def bind(sig: Signals, candidates: list) -> list:
    """返回按分排序的绑定候选。分数与证据都可逐项复核。"""
    out = []
    for c in candidates:
        cs = perceive(c.content)
        strong = _jac(sig.strong | sig.numbers, cs.strong | cs.numbers)
        norms = _contain(sig.norms, cs.norms)
        content = _contain(sig.content, cs.content)

        evidence = []
        if sig.strong & cs.strong:
            evidence.append("strong:" + ",".join(sorted(sig.strong & cs.strong)))
        if sig.norms & cs.norms:
            evidence.append("norms:" + ",".join(sorted(sig.norms & cs.norms)))
        shared = sig.content & cs.content
        if shared:
            evidence.append("content:" + "".join(sorted(shared))[:12])

        # 规范词重合是「同一规则换说法」的主信号；强标识是硬锚；字面只是旁证。
        score = 0.45 * norms + 0.35 * strong + 0.20 * content
        out.append(Binding(c.id, score, strong, norms, content, evidence))

    out.sort(key=lambda b: b.score, reverse=True)
    return out


def margin(bindings: list[Binding]) -> float:
    """第一与第二候选的分差。分差过小说明有歧义，分析层据此拒绝破坏性动作。"""
    if len(bindings) < 2:
        return bindings[0].score if bindings else 0.0
    return bindings[0].score - bindings[1].score