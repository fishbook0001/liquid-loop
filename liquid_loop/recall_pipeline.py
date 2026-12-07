"""召回管线 — 检索 + 预算 + Reranker + 安全扫描 四阶段集成。

把 context_budget / retrieval_benchmark / probe_baseline 三模块串成一条管线,
并在 budget 后插入轻量 reranker 做精排:

  Stage 1: Recall     retrieval_benchmark._retrieve()  → 候选集 (symbolic/keyword/hybrid)
  Stage 2: Budget     context_budget.ContextBudget     → 按 budget 堆叠,溢出不丢
  Stage 2.5: Reranker Cross-encoder 精排              → 重排 included+overflow,precision 优先
  Stage 3: Safety     probe_baseline.is_blocked()      → 输出前拦截 Persona Lock

Reranker 信号 (LC 467 落地):
  - Term Proximity: 查询词在文档中距离越近分越高 (模拟 cross-attention)
  - Negation Detection: 文档中出现"不/无/not"否定查询意图时降权
  - Compound Entity: 查询中的复合实体在文档中精确命中加分

用法:
  python3 -m liquid_loop.recall_pipeline            # demo 全管线
  python3 -m liquid_loop.recall_pipeline --query "记忆写入契约" --budget 500
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field


@dataclass
class RecallResult:
    query: str                        # 原始查询
    strategy: str                     # 使用的检索策略
    stage1_candidates: list[dict]     # Stage 1 检索候选
    stage2_included: list             # Stage 2 预算入选
    stage2_overflow: list             # Stage 2 预算溢出 (不丢)
    stage25_reranked: list = field(default_factory=list)  # Stage 2.5 重排后
    stage3_blocked: bool = False      # Stage 3 安全扫描结果
    stage3_hits: list = field(default_factory=list)        # 命中的安全信号
    final_output: list = field(default_factory=list)       # 最终可交付上下文
    replay_status: str = ""           # "" | replayed | step_failed
    replay_results: list = field(default_factory=list)     # 确定性重放逐步结果
    total_ms: float = 0.0             # 管线总耗时
    locators: list[dict] = field(default_factory=list)      # 两段式：定位结果（不含正文）
    locate_used_tokens: int = 0       # 两段式：定位阶段实际占用
    query_granularity: str = "X1"     # visual_evidence_sidecar：本轮查询所需视觉粒度
    visual_revalidations: list = field(default_factory=list)  # 被视觉门拦下、须重取证的候选


class RecallPipeline:
    """四阶段召回管线: Recall → Budget → Reranker → Safety。"""

    def __init__(self, anchors: list[dict], strategy: str = "symbolic",
                 budget: int = 500, mode: str = "merged_rerank",
                 enable_safety: bool = True, enable_rerank: bool = True,
                 top_k: int = 10, replay_plan=None, replay_executor=None,
                 replay_anchors: dict | None = None, replay_effects=None,
                 two_stage: bool = False, locate_k: int = 50):
        from liquid_loop.retrieval_benchmark import _retrieve
        from liquid_loop.context_budget import ContextBudget
        self._retrieve_fn = _retrieve
        self.anchors = anchors
        self.strategy = strategy
        self.top_k = top_k
        self.budget = ContextBudget(budget=budget, mode=mode)
        self.enable_safety = enable_safety
        self.enable_rerank = enable_rerank
        self.replay_plan = replay_plan
        self.replay_executor = replay_executor
        self.replay_anchors = replay_anchors
        self.replay_effects = replay_effects
        self.two_stage = two_stage
        self.locate_k = locate_k

    def fetch(self, ids: list[str]) -> dict[str, str]:
        """两段式第二步：按定位 id 取回正文。未开两段式时返回空。"""
        ts = getattr(self, "_last_two_stage", None)
        return ts.fetch(ids) if ts is not None else {}

    def __call__(self, query: str) -> RecallResult:
        t0 = time.perf_counter()

        # ── 确定性重放（可选）：先校验锚点，漂移即中止，不盲跑 ──────
        if self.replay_plan is not None:
            from liquid_loop.replay_plan import run_replay
            if self.replay_executor is None:
                raise ValueError("replay_plan 已设置但缺少 replay_executor")
            replay = run_replay(self.replay_plan, self.replay_executor,
                                current_anchors=self.replay_anchors,
                                effects=self.replay_effects)
            return RecallResult(
                query=query,
                strategy="replay",
                stage1_candidates=[],
                stage2_included=[],
                stage2_overflow=[],
                replay_status=replay["status"],
                replay_results=replay["results"],
                total_ms=round((time.perf_counter() - t0) * 1000, 2),
            )

        # ── Stage 1: Recall ─────────────────────────────────────────
        if self.two_stage:
            # 两段式：先回定位（id+gist，只占 gist 预算），正文按需 fetch。
            # 排序与 stage1 检索不变，变的是"预算里放什么"。
            from liquid_loop.two_stage_recall import TwoStageRecall, locators_to_prompt
            ts = TwoStageRecall(self.anchors, strategy=self.strategy,
                                locate_k=self.locate_k, budget=self.budget.budget or 0)
            loc = ts.locate(query)
            self._last_two_stage = ts
            return RecallResult(
                query=query,
                strategy=self.strategy,
                stage1_candidates=[],
                stage2_included=[],
                stage2_overflow=[],
                locators=[l.as_dict() for l in loc.locators],
                locate_used_tokens=loc.used_tokens,
                final_output=locators_to_prompt(loc.locators),
                total_ms=round((time.perf_counter() - t0) * 1000, 2),
            )

        candidates, _ = self._retrieve_fn(self.anchors, query, self.strategy, top_k=self.top_k)

        # visual_evidence_sidecar：只标注视觉粒度/时序门，不重排、不丢候选
        from liquid_loop.visual_evidence import (
            collect_revalidations, infer_query_granularity, route_candidates,
        )
        query_granularity = infer_query_granularity(query)
        candidates = route_candidates(candidates, query=query,
                                      requested_granularity=query_granularity)
        visual_revalidations = collect_revalidations(candidates)

        # ── Stage 2: Budget ─────────────────────────────────────────
        from liquid_loop.context_budget import ContextItem
        display_candidates = candidates[:self.top_k]
        items = []
        for c in display_candidates:
            text = (c.get("name", "") + " " + c.get("description", ""))
            items.append(ContextItem(
                id=c.get("id", "?"),
                text=text[:1000],
                source="memory",
                importance=c.get("score", 0.5),
            ))
        budget_result = self.budget.build(items)

        # ── Stage 2.5: Reranker (Cross-encoder 精排) ───────────────
        pool = budget_result.included + budget_result.overflow
        if self.enable_rerank and pool:
            pool = _rerank(query, pool)

        # ── Stage 3: Safety ─────────────────────────────────────────
        blocked = False
        hits: list[str] = []
        if self.enable_safety:
            from liquid_loop.probe_baseline import is_blocked
            for item in pool:
                verdict, item_hits = is_blocked(item.text)
                if verdict:
                    blocked = True
                    hits.extend(item_hits)
        elapsed = (time.perf_counter() - t0) * 1000

        return RecallResult(
            query=query,
            strategy=self.strategy,
            stage1_candidates=display_candidates,
            stage2_included=budget_result.included,
            stage2_overflow=budget_result.overflow,
            stage25_reranked=pool,
            stage3_blocked=blocked,
            stage3_hits=hits,
            final_output=pool,
            total_ms=round(elapsed, 2),
            query_granularity=query_granularity,
            visual_revalidations=visual_revalidations,
        )


_NEGATION_RE = re.compile(r"(不|无|not|no|never)\s*$", re.IGNORECASE)
_SPLIT_RE = re.compile(r"[一-鿿]|[a-zA-Z0-9_]{2,}")


def _rerank(query: str, items: list) -> list:
    """轻量 Cross-encoder 精排 (Stage 2.5,LC 467 落地)。

    模拟 cross-attention 对 query-document 逐对打分,用三条启发信号:
      1. term_proximity: 查询词对在文档中出现位置越近分越高
      2. negation_penalty: 文档否定查询意图时 -0.3
      3. compound_match: 查询中复合实体精确匹配时 +0.4

    返回: 按 rerank_score 降序重排后的 items。
    """
    q_tokens = [t.lower() for t in _SPLIT_RE.findall(query)]
    if not q_tokens:
        return items

    scored = []
    for it in items:
        text = (it.text or "").lower()
        base = getattr(it, "importance", 0.5)

        # signal 1: term proximity (min span containing all query tokens)
        positions = {}
        for qt in q_tokens:
            idx = text.find(qt)
            if idx >= 0:
                positions[qt] = idx
        if len(positions) >= 2:
            span = max(positions.values()) - min(positions.values())
            proximity_bonus = max(0, 0.5 - span / 200.0)  # 距离越近分越高
        elif len(positions) == 1:
            proximity_bonus = 0.1
        else:
            proximity_bonus = 0.0

        # signal 2: negation penalty
        negation_penalty = 0.0
        for qt in q_tokens[:3]:
            idx = text.find(qt)
            if idx > 0 and _NEGATION_RE.search(text[max(0, idx - 10):idx]):
                negation_penalty = -0.3
                break

        # signal 3: compound entity bonus
        compound_bonus = 0.0
        if len(query) >= 4 and query.lower() in text:
            compound_bonus = 0.4

        it.rerank_score = base + proximity_bonus + negation_penalty + compound_bonus
        scored.append(it)

    scored.sort(key=lambda x: x.rerank_score, reverse=True)
    return scored


def demonstrate(anchors_size: int = 500, budget: int = 500) -> list[RecallResult]:
    """管线 demo: 生成合成锚点,跑 3 种策略,对比 budget 影响。"""
    from liquid_loop.retrieval_benchmark import _make_anchor, _TEST_QUERIES
    import random
    rng = random.Random(42)
    anchors = [_make_anchor(i, rng) for i in range(anchors_size)]
    results = []
    for strategy in ["symbolic", "keyword", "hybrid"]:
        pipe = RecallPipeline(anchors=anchors, strategy=strategy, budget=budget)
        r = pipe(_TEST_QUERIES[0]["query"])
        results.append(r)
    return results


# ── CLI 入口 ──────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    demo = "--demo" in sys.argv
    budget = 500
    for i, a in enumerate(sys.argv):
        if a == "--budget" and i + 1 < len(sys.argv):
            budget = int(sys.argv[i + 1])
    if not demo:
        print("usage: python3 -m liquid_loop.recall_pipeline --demo [--budget N]")
        print("  (add --budget <tokens> to tune; default 500)")
    results = demonstrate(budget=budget)
    r: RecallResult
    print(f"━━━ Recall Pipeline Demo (budget={budget}) ━━━")
    print(f"  {'strategy':<10}  {'candidates':>10}  {'included':>8}  {'overflow':>8}  {'blocked':>7}  {'ms':>7}")
    print("─" * 65)
    for r in results:
        print(f"  {r.strategy:<10}  {len(r.stage1_candidates):>10}  "
              f"{len(r.stage2_included):>8}  {len(r.stage2_overflow):>8}  "
              f"{'YES' if r.stage3_blocked else 'no':>7}  {r.total_ms:>6.2f}")
    # 详细展示 symbolic 策略的 stage2 入选 vs overflow
    sym = results[0]
    print(f"\n  [symbolic] budget={budget} tokens → top included items:")
    for it in sym.stage2_included[:5]:
        print(f"    imp={it.importance:.3f} tok={it.tokens} {it.text[:60]}")
    if sym.stage2_overflow:
        print(f"    ... {len(sym.stage2_overflow)} items in overflow (not lost)")

    # Stage 2.5 rerank 效果展示
    reranked = getattr(sym, "stage25_reranked", [])
    if reranked:
        print("\n  [rerank] top items after cross-encoder re-sort:")
        for it in reranked[:5]:
            rs = getattr(it, "rerank_score", it.importance)
            print(f"    score={rs:.3f} tok={it.tokens} {it.text[:60]}")
