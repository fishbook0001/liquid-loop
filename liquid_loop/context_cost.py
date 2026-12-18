"""上下文编辑前缀复用 FLOPs 相对计量。

## 输入 / 输出槽位
- 输入：模型常量与编辑前后序列；输出可复现的相对成本口径（非精确硬件计数）。

## 现行判定条件
- 未编辑：只 prefill 新增 token，复用上一轮完整前缀。
- 中段编辑：从第一个不匹配点起，旧后缀 re-prefill，新后缀 prefill；decode 每轮生成 token 照常计。

## 历史与边界依据
- 蒸馏 CLM / 军师 #05 candidate03。
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any


@dataclass(frozen=True)
class ModelConstants:
    """模型规模常量：层数与隐藏维度。"""
    n_layers: int
    hidden: int

    def linear_flops(self, tokens: int) -> float:
        """2 * N_body * tokens 的线性近似；N_body 用 layers*hidden 作代理。"""
        return 2.0 * float(self.n_layers) * float(self.hidden) * float(max(0, tokens))


@dataclass(frozen=True)
class CostReport:
    """成本报告：预填/重填/解码 token、缓存命中与总 FLOPs。"""
    prefill_tokens: int
    reprefill_tokens: int
    decode_tokens: int
    cache_hit_tokens: int
    total_flops: float

    def to_dict(self) -> dict:
        return asdict(self)


def _edit_start(edit_spans: Any, turn_index: int, fallback: int) -> int | None:
    if not edit_spans:
        return None
    if isinstance(edit_spans, dict):
        value = edit_spans.get(turn_index) or edit_spans.get(str(turn_index))
        return None if value is None else int(value)
    for span in edit_spans:
        if isinstance(span, dict) and int(span.get("turn", -1)) == turn_index:
            return int(span.get("at", fallback))
        if isinstance(span, int):
            return span
    return None


def prefix_reuse_flops(
    turns: list[dict],
    model_constants: ModelConstants,
    edit_spans: Any = None,
) -> CostReport:
    """turns: [{prompt_tokens, generated_tokens}, ...]，按轮次顺序。"""
    if not turns:
        return CostReport(0, 0, 0, 0, 0.0)

    prefill = reprefill = decode = cache_hit_total = 0
    prev_prompt = 0
    for i, turn in enumerate(turns):
        prompt = max(0, int(turn.get("prompt_tokens", 0)))
        gen = max(0, int(turn.get("generated_tokens", 0)))
        start = _edit_start(edit_spans, i, prompt)
        if start is None:
            hit = min(prev_prompt, prompt)
            prefill += max(0, prompt - hit)
        else:
            hit = max(0, min(int(start), prev_prompt, prompt))
            prefill += max(0, prompt - hit)
            reprefill += max(0, prev_prompt - hit)
        cache_hit_total += hit
        decode += gen
        prev_prompt = prompt

    total = model_constants.linear_flops(prefill + reprefill + decode)
    return CostReport(prefill, reprefill, decode, cache_hit_total, total)
