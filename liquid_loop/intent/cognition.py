"""认知层：把感知到的信号对齐到已有记忆。

这一层是意图识别真正的难点所在。单看一句话无法判断它是不是「换了个说法
讲同一件事」，因为字面信息此时已经用尽了。但如果把它放到已有记忆上，
问题就变成「它指向哪一条」，而指向关系是可以判定的。

所以认知层的输出不是标签，是绑定：
  这句话在说记忆里的哪一条，靠什么证据这么认为，与第二候选差多少。

margin 很重要：绑定分数接近时说明存在歧义，此时不应做覆写这种破坏性动作。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .perception import Signals, perceive


@dataclass
class Candidate:
    id: str
    content: str


@dataclass
class Binding:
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


def margin(bindings: list) -> float:
    """第一与第二候选的分差。分差过小说明有歧义，分析层据此拒绝破坏性动作。"""
    if len(bindings) < 2:
        return bindings[0].score if bindings else 0.0
    return bindings[0].score - bindings[1].score