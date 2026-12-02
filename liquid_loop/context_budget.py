"""上下文预算控制器（蒸馏自 LC_459 DSH 上下文预算模式 + 液环 cognitive_budget.py 框架）。

设计:
  - 分离"框架逻辑"与"参数”（响应 LC_453 框架-参数分离候选）
  - 给定 token 预算,按重要性降序堆叠证据直到预算耗尽
  - 超出预算的证据移至 overflow,不丢弃（守液环零丢失铁律）

预算模式:
  - memory_only: 仅从 memory_entries 选取
  - raw_history: 仅从会话历史选取
  - merged_rerank: memory + raw 双通道合并（对应 AgentCard.retrieval_modes）
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass
class ContextItem:
    id: str
    text: str
    source: str = "memory"        # memory | raw | external
    importance: float = 1.0       # 0..1
    tokens: int = 0               # 估算 token 数
    created_at: str = ""          # ISO timestamp
    metadata: dict = field(default_factory=dict)


@dataclass
class BudgetResult:
    budget: int                       # 配置的总预算
    used: int                         # 实际使用
    included: list[ContextItem]       # 入选
    overflow: list[ContextItem]       # 超出预算但未丢
    dropped_by_budget: int = 0        # 因预算被排除数（不删数据）


class ContextBudget:
    """上下文预算控制器。"""

    DEFAULT_BUDGET = int(os.environ.get("LIQUID_CONTEXT_BUDGET", "0"))  # 0 = 不限制

    def __init__(self, budget: int = 0, mode: str = "merged_rerank"):
        self.budget = budget or self.DEFAULT_BUDGET
        self.mode = mode  # memory_only | raw_history | merged_rerank

    @staticmethod
    def estimate_tokens(text: str) -> int:
        """字符/4 启发式（与 context_compress.py 一致）。"""
        return max(1, len(text or "") // 4)

    def _estimate_all(self, items: list[ContextItem]) -> None:
        for it in items:
            if it.tokens == 0:
                it.tokens = self.estimate_tokens(it.text)

    def build(self, items: list[ContextItem]) -> BudgetResult:
        """按 importance 降序堆叠直到预算耗尽。"""
        if not items:
            return BudgetResult(budget=self.budget, used=0, included=[], overflow=[])

        self._estimate_all(items)

        # 过滤模式
        if self.mode == "memory_only":
            items = [i for i in items if i.source == "memory"]
        elif self.mode == "raw_history":
            items = [i for i in items if i.source == "raw"]

        # 按重要性降序
        ranked = sorted(items, key=lambda x: x.importance, reverse=True)

        if self.budget <= 0:
            # 不限制
            return BudgetResult(
                budget=0, used=sum(i.tokens for i in ranked),
                included=ranked, overflow=[])

        included, overflow = [], []
        used = 0
        for it in ranked:
            if used + it.tokens <= self.budget:
                included.append(it)
                used += it.tokens
            else:
                overflow.append(it)

        return BudgetResult(
            budget=self.budget, used=used,
            included=included, overflow=overflow,
            dropped_by_budget=len(overflow))

    @staticmethod
    def format_prompt(result: BudgetResult, header: str = "# Memory Context") -> str:
        """把入选 items 格式化为 prompt 片段。"""
        lines = [header, f"<!-- budget={result.budget} used={result.used} "
                  f"items={len(result.included)} overflow={len(result.overflow)} -->"]
        for it in result.included:
            lines.append(f"[{it.source}|imp={it.importance:.2f}] {it.text[:500]}")
        if result.overflow:
            lines.append(f"<!-- {len(result.overflow)} items in overflow (not shown) -->")
        return "\n".join(lines)
