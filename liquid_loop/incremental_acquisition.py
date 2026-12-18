"""记忆覆盖感知的增量获取：先查覆盖率，再定检索深度。

## 输入 / 输出槽位
- 输入：主题覆盖率、预算、候选证据；输出 reuse / gap_search / decompose / insufficient_budget 决策。

## 现行判定条件
- ``coverage >= 0.8`` reuse，不消耗预算；``0.2 <= coverage < 0.8`` gap_search 只补缺口；
  ``coverage < 0.2`` decompose，拆最多 3 个子问题；``预算 <= 0`` insufficient_budget，不检索。
- artifact 必须带 source_refs；无证据抛 InsufficientEvidence，禁止编造。

## 历史与边界依据
- 蒸馏 ProAct / 军师 #04 candidate02；阈值 REUSE_THRESHOLD=0.8、DECOMPOSE_THRESHOLD=0.2。
"""

from __future__ import annotations

from dataclasses import dataclass, asdict, field
from typing import Iterable, Literal

REUSE_THRESHOLD = 0.8
DECOMPOSE_THRESHOLD = 0.2
MAX_SUBQUERIES = 3

Mode = Literal["reuse", "gap_search", "decompose", "insufficient_budget"]


class InsufficientEvidence(ValueError):
    """没有可追溯证据时拒绝生成 artifact。"""


@dataclass(frozen=True)
class AcquisitionPlan:
    """采集计划：模式、查询列表与原因。"""
    mode: Mode
    queries: list[str] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Evidence:
    """证据条目：来源 URL 与摘要。"""
    url: str
    summary: str = ""


@dataclass(frozen=True)
class Artifact:
    """产物：摘要与来源引用清单。"""
    summary: str
    source_refs: list[str]


def plan_acquisition(
    candidate: str,
    memory_coverage: float,
    budget_tokens: int,
    missing_topics: Iterable[str] | None = None,
) -> AcquisitionPlan:
    """按记忆覆盖率、token 预算与缺失主题生成采集计划。"""
    if budget_tokens <= 0:
        return AcquisitionPlan("insufficient_budget", [], "no_idle_budget")

    coverage = max(0.0, min(1.0, float(memory_coverage)))
    if coverage >= REUSE_THRESHOLD:
        return AcquisitionPlan("reuse", [], "memory_coverage_sufficient")

    gaps = [x.strip() for x in (missing_topics or []) if str(x).strip()]
    if coverage >= DECOMPOSE_THRESHOLD:
        queries = gaps or [candidate]
        return AcquisitionPlan("gap_search", queries[:MAX_SUBQUERIES], "partial_coverage")

    base = gaps or [candidate]
    return AcquisitionPlan("decompose", base[:MAX_SUBQUERIES], "low_coverage")


def build_artifact(summary: str, evidence: Iterable[Evidence]) -> Artifact:
    """汇总证据 URL 生成产物；无来源引用抛 InsufficientEvidence。"""
    refs = [e.url.strip() for e in evidence if str(getattr(e, "url", "")).strip()]
    if not refs:
        raise InsufficientEvidence("no_source_refs")
    return Artifact(summary=summary.strip(), source_refs=refs)
