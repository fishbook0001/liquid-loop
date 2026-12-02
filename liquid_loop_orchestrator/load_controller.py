"""N5 负载切换控制器 — 复用 auction_route.route + recall_filter.adaptive_recall（蒸馏 #203 RAID）。

负载感知路由（统一控制器）：
  load < 0.5  → redundant_verify 冗余交叉验证（多路互验提精度）
  load >= 0.5 → specialized_capacity 弱耦合分工（省算力扩容量）
  异常        → fail_open（路由悬空不崩 / 召回返回空 + 标记）

负载度量来源：外部注入 load_probe（推荐复用 lc_perceive 真实负载探针或 cost_meter 用量），
本组件不另造度量；探针异常回落缓存负载（fail-open）。
"""
from __future__ import annotations

from typing import Callable, Optional

from liquid_loop.auction_route import route, Bid, RouteDecision
from liquid_loop.recall_filter import adaptive_recall

REDUNDANT_THRESHOLD = 0.5  # 负载切换阈值（与 #203 一致：<0.5 冗余 / >=0.5 分工）


class LoadController:
    """编排级 RAID 负载控制器：路由 + 检索的负载感知包装。"""

    def __init__(
        self,
        load: float = 0.3,
        threshold: float = REDUNDANT_THRESHOLD,
        load_probe: Optional[Callable[[], float]] = None,
    ):
        self._load = max(0.0, min(1.0, float(load)))
        self.threshold = threshold
        self._load_probe = load_probe  # 复用 lc_perceive / cost_meter 的负载度量注入点

    # ── 负载 ─────────────────────────────────────────────────────
    def set_load(self, load: float) -> None:
        self._load = max(0.0, min(1.0, float(load)))

    def measure_load(self) -> float:
        if self._load_probe is not None:
            try:
                v = float(self._load_probe())
                return max(0.0, min(1.0, v))
            except Exception:
                return self._load  # fail-open：探针异常回落缓存
        return self._load

    def mode(self) -> str:
        """返回当前协作模式：redundant_verify | specialized_capacity。"""
        return "redundant_verify" if self.measure_load() < self.threshold else "specialized_capacity"

    # ── 拍卖路由（复用 auction_route.route）──────────────────────
    def route(self, task_state: dict, bids: list) -> RouteDecision:
        """按当前负载把 bids 交给拍卖路由；异常 fail-open 悬空（不崩）。

        bids 元素可为 Bid 实例或兼容 dict（agent_id/declared_capability/confidence/bid_value）。
        """
        try:
            bid_objs: list[Bid] = []
            for b in bids:
                if isinstance(b, Bid):
                    bid_objs.append(b)
                elif isinstance(b, dict):
                    bid_objs.append(Bid(**b))
                else:
                    continue
            return route(task_state=task_state, bids=bid_objs)
        except Exception as e:
            return RouteDecision(
                winner=None,
                rationale=f"route fail_open: {e}",
                disclosed_confidence=0.0,
                rejected=[],
                runner_up=None,
            )

    # ── RAID 检索（复用 recall_filter.adaptive_recall）────────────
    def recall(self, query: str, candidates: list, k: int = 5, redundancy: int = 3) -> tuple:
        """低载冗余交叉验证 ↔ 高载分工扩容量；异常 fail_open。返回 (list, meta)。"""
        try:
            return adaptive_recall(
                query=query,
                candidates=candidates,
                load=self.measure_load(),
                k=k,
                redundancy=redundancy,
            )
        except Exception as e:
            return [], {"mode": "fail_open", "load": self.measure_load(), "error": str(e)}

    def __repr__(self) -> str:
        return f"LoadController(load={self.measure_load():.2f}, mode={self.mode()}, threshold={self.threshold})"
