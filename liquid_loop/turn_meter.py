"""FreeHand 落地原语：每轮计量回灌 + 硬止损判据（军师 20261205_FreeHand · 零 LLM）。

来源：arXiv:2612.02442《Freehand: The Bitter Lesson Comes to Agent Harnesses》
（microsoft/FreeHand，MIT，一手核验 2026-12-05）。

FreeHand 的极简 harness 只给模型一个 shell、一份自己可编辑的记忆、一块计量表。
这块表不是给人看的装饰，而是**每轮往对话里追加一行状态**，源码
`src/freehand/runtime/agent.py::status_line()` 的原样格式：

    [harness] turn 7 | context 41,203 / 200,000 tokens | total in 88,110
    (cached 60,032) out 2,140 | $0.42 | 3.6 min elapsed

配套两个硬止损：`max_cost_usd`（累计成本越过即停）、`max_turns`。

液环现状：`cost_meter` 只有**调用前**的 `period_spend` / `check_budget`，
没有任何东西把「这轮花了多少、上下文占多少、还剩多少」回灌给决策方。
本原语补这一层，只做三件事：

  · observe()      —— 每轮读一次用量，累计成快照（纯记账，不调模型）
  · status_line()  —— 把快照写成确定性的一行，可直接塞回上下文
  · advise()       —— 由快照给出 continue / compress / stop 三选一 + 理由

论文自己的限定写进了 `model_tier`：极简 harness 只在前沿模型上赢，
「with lower-tier models the first-party harnesses win again」。所以弱模型
（`model_tier="small"`）拿到的建议更保守——同样的上下文占用，小模型先压缩。

依赖：仅标准库。确定性：时间由调用方传入，不读系统时钟。
"""
from __future__ import annotations

from dataclasses import dataclass, field

TIERS = ("frontier", "mid", "small")

# 上下文占用分带；弱模型提前一档收紧（论文的限定直接体现在这里）
_SOFT = {"frontier": 0.80, "mid": 0.70, "small": 0.55}
_HARD = {"frontier": 0.92, "mid": 0.85, "small": 0.75}

# 成本占预算的比例分带
_COST_SOFT = 0.70
_COST_HARD = 0.95


@dataclass
class TurnSnapshot:
    """一轮结束时的用量快照（字段对齐 FreeHand 的 status_line）。"""
    turn: int = 0
    context_tokens: int = 0
    window_tokens: int = 0
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    elapsed_s: float = 0.0
    cost_known: bool = True
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = {
            "turn": self.turn,
            "context_tokens": self.context_tokens,
            "window_tokens": self.window_tokens,
            "input_tokens": self.input_tokens,
            "cached_tokens": self.cached_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": round(self.cost_usd, 6),
            "elapsed_s": round(self.elapsed_s, 3),
            "cost_known": self.cost_known,
        }
        if self.extra:
            d["extra"] = dict(self.extra)
        return d


class TurnMeter:
    """累计用量 + 每轮状态行 + 三选一建议。

    用法（零侵入）：
        m = TurnMeter(window_tokens=200_000, max_cost_usd=2.0, model_tier="frontier")
        m.observe(context_tokens=41_203, input_tokens=9_800, cached_tokens=6_000,
                  output_tokens=310, cost_usd=0.06, elapsed_s=12.5)
        ctx_line = m.status_line()      # 塞回对话
        action, why = m.advise()        # continue / compress / stop
    """

    def __init__(self, window_tokens: int = 0, max_cost_usd: float | None = None,
                 max_turns: int | None = None, model_tier: str = "frontier",
                 soft_context: float | None = None, hard_context: float | None = None) -> None:
        if model_tier not in TIERS:
            raise ValueError(f"model_tier 必须是 {TIERS} 之一，收到 {model_tier!r}")
        self.window_tokens = max(0, int(window_tokens or 0))
        self.max_cost_usd = None if max_cost_usd is None else float(max_cost_usd)
        self.max_turns = None if max_turns is None else int(max_turns)
        self.model_tier = model_tier
        self.soft_context = _SOFT[model_tier] if soft_context is None else float(soft_context)
        self.hard_context = _HARD[model_tier] if hard_context is None else float(hard_context)
        if self.soft_context > self.hard_context:
            raise ValueError("soft_context 不能大于 hard_context")
        self.snap = TurnSnapshot()

    # ---- 记账 ----------------------------------------------------------------
    def observe(self, *, context_tokens: int | None = None, input_tokens: int = 0,
                cached_tokens: int = 0, output_tokens: int = 0, cost_usd: float | None = None,
                elapsed_s: float = 0.0, cost_known: bool = True, turn: int | None = None,
                window_tokens: int | None = None, **extra) -> TurnSnapshot:
        """累加一轮用量。成本传 None 表示这一轮价格未知（不累加，也不假装 0）。"""
        s = self.snap
        s.turn = s.turn + 1 if turn is None else int(turn)
        if context_tokens is not None:
            s.context_tokens = max(0, int(context_tokens))
        if window_tokens is not None:
            self.window_tokens = max(0, int(window_tokens))
        s.window_tokens = self.window_tokens
        s.input_tokens += max(0, int(input_tokens))
        s.cached_tokens += max(0, int(cached_tokens))
        s.output_tokens += max(0, int(output_tokens))
        if cost_usd is None:
            s.cost_known = False
        else:
            s.cost_usd += float(cost_usd)
        s.elapsed_s += max(0.0, float(elapsed_s))
        if extra:
            s.extra.update(extra)
        return s

    # ---- 读数 ----------------------------------------------------------------
    def context_ratio(self) -> float:
        if self.window_tokens <= 0:
            return 0.0
        return min(1.0, self.snap.context_tokens / self.window_tokens)

    def cost_ratio(self) -> float:
        if not self.max_cost_usd:
            return 0.0
        return min(1.0, self.snap.cost_usd / self.max_cost_usd)

    def status_line(self) -> str:
        """确定性一行，格式照 FreeHand 的 status_line()，价格未知时不编造金额。"""
        s = self.snap
        ctx = f"{s.context_tokens:,}"
        window = f" / {self.window_tokens:,}" if self.window_tokens else ""
        cost = f" | ${s.cost_usd:.2f}" if s.cost_known else ""
        return (f"[harness] turn {s.turn} | context {ctx}{window} tokens | "
                f"total in {s.input_tokens:,} (cached {s.cached_tokens:,}) out {s.output_tokens:,}"
                f"{cost} | {s.elapsed_s / 60:.1f} min elapsed")

    # ---- 判据 ----------------------------------------------------------------
    def should_stop(self) -> tuple[bool, str]:
        """硬止损：只认论文里那两个显式上限，不猜。"""
        if self.max_turns is not None and self.snap.turn >= self.max_turns:
            return True, f"max_turns={self.max_turns} reached"
        if self.max_cost_usd is not None and self.snap.cost_usd >= self.max_cost_usd:
            return True, f"max_cost_usd={self.max_cost_usd} reached"
        return False, ""

    def advice_band(self) -> str:
        """ok / soft / hard，取上下文与成本两条线里更紧的那条。"""
        ctx, cost = self.context_ratio(), self.cost_ratio()
        band = "ok"
        if ctx >= self.hard_context or cost >= _COST_HARD:
            band = "hard"
        elif ctx >= self.soft_context or cost >= _COST_SOFT:
            band = "soft"
        return band

    def advise(self) -> tuple[str, str]:
        """三选一：stop / compress / continue，附可读理由。"""
        stop, why = self.should_stop()
        if stop:
            return "stop", why
        band = self.advice_band()
        ctx, cost = self.context_ratio(), self.cost_ratio()
        if band == "hard":
            if ctx >= self.hard_context and cost >= _COST_HARD:
                return "compress", f"context {ctx:.0%} 与成本 {cost:.0%} 同时触顶，先压上下文再谈收尾"
            if ctx >= self.hard_context:
                return "compress", f"context {ctx:.0%} ≥ {self.hard_context:.0%}（{self.model_tier}）"
            return "stop", f"成本已用 {cost:.0%}，继续做会越过 max_cost_usd"
        if band == "soft":
            if cost >= _COST_SOFT:
                return "compress", f"成本已用 {cost:.0%}，用压缩换轮次"
            return "compress", f"context {ctx:.0%} ≥ {self.soft_context:.0%}（{self.model_tier}）"
        return "continue", f"context {ctx:.0%} / 成本 {cost:.0%}，都在安全带内"


def status_for(turns: list[dict], **meter_kwargs) -> dict:
    """便捷入口：喂一串轮次用量，出最后一行状态 + 建议（给 CLI / 脚本用）。"""
    m = TurnMeter(**meter_kwargs)
    for t in turns:
        m.observe(**{k: v for k, v in t.items()})
    action, why = m.advise()
    return {
        "status_line": m.status_line(),
        "band": m.advice_band(),
        "action": action,
        "reason": why,
        "snapshot": m.snap.to_dict(),
    }
