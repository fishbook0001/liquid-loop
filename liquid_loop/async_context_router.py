"""async_context_router.py — 慢规划 / 快执行上下文路由原语（蒸馏 AHA-WAM #d922）

把 AHA-WAM 的异步双流抽象成液环可调用的最小底座：

    slow planner  → 低频率写入 PlanFrame（滚动窗口，默认 6 帧）
    fast executor → 每个执行步只读缓存，用最新观测生成 routing queries
                   对缓存条目做门控加权，不重跑 slow planner

设计边界：
    - 只处理后端路由，不绑定机器人动作、不加载 7.23B 权重；
    - 纯标准库，零外部依赖，Python 3.9 兼容；
    - 失败 fail-open：缓存空 / 路由异常 → 返回上一版上下文，不阻塞执行。

用法：
    router = AsyncContextRouter(agent_id="doubao", max_frames=6, top_k=3)
    router.publish_plan(tick=0, summary="初始规划", items=["整理桌面", "收纳盘子"])
    router.publish_plan(tick=8, summary="更新规划", items=["叠毛巾", "整理桌面"])
    routed = router.route("现在先叠毛巾")
    print(routed.to_dict())

或直接演示：
    python3 -c "from liquid_loop.async_context_router import main; raise SystemExit(main(['demo']))"
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Optional

from .identity import require_agent_id
from .bounded_replan import (
    DEFAULT_MAX_CHANGES,
    DEFAULT_MIN_INTERVAL,
    UnboundedReplan,
    bounded_replan,
)

_TOKEN_RE = re.compile(r"[一-鿿]+|[a-zA-Z0-9]+")
_DEFAULT_MAX_FRAMES = 6
_DEFAULT_TOP_K = 3
_RECENCY_BONUS = 0.10


@dataclass(frozen=True)
class PlanFrame:
    """slow planner 的一帧输出。items 是可被执行端消费的短上下文条目。"""

    tick: int
    summary: str
    items: tuple[str, ...] = ()
    agent_id: str = ""

    def to_dict(self) -> dict:
        return {"tick": self.tick, "summary": self.summary,
                "items": list(self.items), "agent_id": self.agent_id}


@dataclass(frozen=True)
class RoutedContext:
    """fast executor 每步拿到的路由结果。weights 与 selected 一一对应。"""

    frame_tick: int
    queries: tuple[str, ...]
    selected: tuple[str, ...]
    weights: tuple[float, ...]
    fallback: bool = False
    note: str = ""

    def to_dict(self) -> dict:
        return {
            "frame_tick": self.frame_tick,
            "queries": list(self.queries),
            "selected": list(self.selected),
            "weights": [round(w, 4) for w in self.weights],
            "fallback": self.fallback,
            "note": self.note,
        }


def _terms(text: str) -> list[str]:
    """中文取 2-gram，英文/数字取整词；避免单字噪声。"""
    out: list[str] = []
    for m in _TOKEN_RE.finditer(text or ""):
        s = m.group(0)
        if s.isascii():
            out.append(s.lower())
            continue
        if len(s) == 1:
            out.append(s)
            continue
        out.extend(s[i : i + 2] for i in range(len(s) - 1))
    return out


def _query_terms(observation: str, plan_items: Iterable[str], limit: int = 3) -> tuple[str, ...]:
    """用最新观测生成 routing queries。

    优先选在计划条目中出现过的 2-gram，保证 query 不是空泛词；
    若全不命中，退回观测词频最高的项。
    """
    terms = _terms(observation)
    if not terms:
        return ()
    counts = Counter(terms)
    item_text = " ".join(plan_items)
    ranked = sorted(
        set(terms),
        key=lambda t: (0 if t in item_text else 1, -counts[t], -len(t), t),
    )
    return tuple(ranked[: max(1, limit)])


def phase_offset(step: int, ratio: int = 8, offset: int = 0) -> int:
    """返回执行步在规划窗口内的相位（0..ratio-1）。

    AHA-WAM 用相位偏移训练执行器适应规划器—执行器错位；这里提供确定性版本，
    调用方可对 offset 做随机抖动，构造训练/测试样本。
    """
    if ratio <= 0:
        raise ValueError("ratio must be > 0")
    return (int(step) + int(offset)) % int(ratio)


class PlanCache:
    """滚动计划缓存（FIFO，默认 6 帧，对应论文历史帧上限）。"""

    def __init__(self, max_frames: int = _DEFAULT_MAX_FRAMES):
        if max_frames < 1:
            raise ValueError("max_frames must be >= 1")
        self.max_frames = int(max_frames)
        self._frames: list[PlanFrame] = []

    @property
    def frames(self) -> tuple[PlanFrame, ...]:
        return tuple(self._frames)

    def __len__(self) -> int:
        return len(self._frames)

    def append(self, frame: PlanFrame) -> None:
        if not isinstance(frame, PlanFrame):
            raise TypeError("frame must be PlanFrame")
        # 同 tick 覆盖；乱序到达也按 tick 排序，保留最近 max_frames 帧
        self._frames = [f for f in self._frames if f.tick != frame.tick]
        self._frames.append(frame)
        self._frames.sort(key=lambda f: f.tick)
        if len(self._frames) > self.max_frames:
            self._frames = self._frames[-self.max_frames :]

    def latest(self) -> Optional[PlanFrame]:
        return self._frames[-1] if self._frames else None

    def route(self, observation: str, top_k: int = _DEFAULT_TOP_K) -> RoutedContext:
        latest = self.latest()
        if latest is None:
            return RoutedContext(0, (), (), (), fallback=True, note="no_plan_cache")

        items: list[str] = [item for frame in self._frames for item in frame.items]
        if not items:
            return RoutedContext(
                latest.tick, (), (), (), fallback=True, note="plan_cache_empty_items"
            )

        queries = _query_terms(observation, items, limit=3)
        query_weights = tuple(1.0 / (i + 1) for i in range(len(queries)))
        query_total = sum(query_weights) or 1.0
        scored: list[tuple[float, int, str]] = []
        for idx, frame in enumerate(self._frames):
            age = len(self._frames) - 1 - idx
            for item in frame.items:
                overlap = sum(
                    w for q, w in zip(queries, query_weights) if q in item
                )
                score = overlap / query_total + _RECENCY_BONUS / (1 + age)
                scored.append((score, frame.tick, item))

        scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
        selected: list[str] = []
        selected_scores: list[float] = []
        for score, _tick, item in scored:
            if item in selected:
                continue
            selected.append(item)
            selected_scores.append(score)
            if len(selected) >= max(1, top_k):
                break

        if not selected:
            return RoutedContext(
                latest.tick, queries, (), (), fallback=True, note="route_empty"
            )

        total = sum(selected_scores) or 1.0
        weights = tuple(s / total for s in selected_scores)
        note = "matched" if any(s > _RECENCY_BONUS for s in selected_scores) else "no_query_match"
        return RoutedContext(latest.tick, queries, tuple(selected), weights, fallback=False, note=note)


class AsyncContextRouter:
    """慢规划缓存 + 快执行路由的门面；执行端只调用 route()。"""

    def __init__(self, agent_id: str, max_frames: int = _DEFAULT_MAX_FRAMES,
                 top_k: int = _DEFAULT_TOP_K,
                 min_interval: int = DEFAULT_MIN_INTERVAL,
                 max_changes: int = DEFAULT_MAX_CHANGES):
        # 身份先于状态：没有归属的规划帧不允许进缓存
        self.agent_id = require_agent_id(agent_id, where="AsyncContextRouter")
        self.cache = PlanCache(max_frames=max_frames)
        self.top_k = max(1, int(top_k))
        self.min_interval = int(min_interval)
        self.max_changes = int(max_changes)
        self._last = RoutedContext(0, (), (), (), fallback=True, note="no_route_yet")

    @property
    def frames(self) -> tuple[PlanFrame, ...]:
        return self.cache.frames

    def publish_plan(self, tick: int, summary: str, items: Iterable[str],
                     force: bool = False) -> PlanFrame:
        """slow planner 写入一帧；items 建议 1~5 条短句。

        TacoMAS 有界重规划闸：两次改动至少隔 min_interval 步，单次至多改
        max_changes 处；越界抛 UnboundedReplan，不静默丢帧。force=True 是
        人工显式越权（如事故恢复），调用方自负其责。
        """
        items = tuple(str(x) for x in items)
        prev = self.cache.frames[-1] if self.cache.frames else None
        decision = bounded_replan(
            prev.tick if prev else None,
            prev.items if prev else (),
            tick,
            items,
            min_interval=self.min_interval,
            max_changes=self.max_changes,
        )
        if not decision.ok and not force:
            raise UnboundedReplan(decision.reason)
        frame = PlanFrame(tick=int(tick), summary=str(summary), items=items,
                          agent_id=self.agent_id)
        self.cache.append(frame)
        return frame

    def route(self, observation: str, top_k: Optional[int] = None) -> RoutedContext:
        """fast executor 每步调用；只读缓存，不触发 slow planner。"""
        try:
            ctx = self.cache.route(observation, self.top_k if top_k is None else top_k)
        except Exception as exc:  # fail-open：路由异常退回上一版上下文
            return RoutedContext(
                self._last.frame_tick,
                self._last.queries,
                self._last.selected,
                self._last.weights,
                fallback=True,
                note="route_error:%s" % (str(exc)[:80],),
            )
        if ctx.fallback and not ctx.selected:
            ctx = RoutedContext(
                self._last.frame_tick,
                ctx.queries or self._last.queries,
                self._last.selected,
                self._last.weights,
                fallback=True,
                note=ctx.note,
            )
        self._last = ctx
        return ctx


def _demo() -> int:
    router = AsyncContextRouter(agent_id="doubao", max_frames=6, top_k=3)
    router.publish_plan(0, "初始规划：先清理桌面", ["整理桌面", "收纳盘子", "叠毛巾"])
    router.publish_plan(8, "更新规划：先处理毛巾", ["叠毛巾", "整理桌面"])
    result = router.route("现在先叠毛巾，再整理桌面")
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    print("phase_offset(9, ratio=8) =", phase_offset(9, ratio=8))
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("demo", "--demo"):
        return _demo()
    print("usage: python3 -c \"from liquid_loop.async_context_router import main; raise SystemExit(main(['demo']))\"", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
