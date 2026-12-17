"""N4 安全刹车装配：复用 guard 原语做升级判定与确认闸，不重复实现判定逻辑。

## 输入 / 输出槽位
- ``SafetyBrake.check(confidence, irreversible, over_budget)`` → ``Escalation``
  （escalate、redlines、detail）。
- ``require_confirm(action, risk)`` → True 放行 / False 拦截待人工；能力菜单与感知门控方法透传 guard 组件。

## 现行判定条件
- 三红线命中任一即升级交回人：``confidence < 0.5``（low_confidence）、irreversible、over_budget。
- risk=high 默认拦截；人工确认回调异常按不通过处理（fail-safe）。
- 全部判定逻辑委托 ``liquid_loop.guard``；本模块只做装配与决策簿记。

## 历史与边界依据
- 三红线口径蒸馏 #198 approval-escalation-gate；审批是方向盘纠偏，不是终止。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from liquid_loop.guard import should_escalate, confirm_gate, CapabilityMenu, PerceptionGate


@dataclass
class Escalation:
    """一次升级检查的结果（可解释）。"""

    escalate: bool
    redlines: list[str] = field(default_factory=list)   # 命中的红线名
    detail: str = ""

    def as_dict(self) -> dict:
        return {"escalate": self.escalate, "redlines": self.redlines, "detail": self.detail}


class SafetyBrake:
    """编排驱动的安全刹车装配层。

    用法：
        sb = SafetyBrake()
        esc = sb.check(confidence=0.4)          # 低置信 → escalate
        if esc.escalate: 交回人
        ok = sb.require_confirm("delete_file", risk="high")   # 人工确认闸
    """

    def __init__(
        self,
        menu: Optional[CapabilityMenu] = None,
        gate: Optional[PerceptionGate] = None,
        auto_approve: bool = False,
        human_confirm: Optional[Callable[[str, str], bool]] = None,
    ):
        self.menu = menu or CapabilityMenu()
        self.gate = gate or PerceptionGate()
        self.auto_approve = auto_approve          # 全局自动放行（默认 False，安全优先）
        self._human_confirm = human_confirm       # 注入人工确认回调；None → confirm_gate 默认行为

    # ── 三红线升级刹车（复用 guard.should_escalate）────────────────
    def check(self, confidence: float = 1.0, irreversible: bool = False,
              over_budget: bool = False) -> Escalation:
        redlines: list[str] = []
        if confidence < 0.5:
            redlines.append("low_confidence")
        if irreversible:
            redlines.append("irreversible")
        if over_budget:
            redlines.append("over_budget")
        escalate = should_escalate(
            confidence=confidence, irreversible=irreversible, over_budget=over_budget,
        )
        return Escalation(
            escalate=escalate,
            redlines=redlines,
            detail=f"conf={confidence:.2f} irreversible={irreversible} over_budget={over_budget}",
        )

    # ── 高危确认闸（复用 guard.confirm_gate）──────────────────────
    def require_confirm(self, action: str, risk: str = "high") -> bool:
        """返回 True=放行；False=拦截待人工。risk=high 默认拦截。"""
        if self._human_confirm is not None:
            try:
                return bool(self._human_confirm(action, risk))
            except Exception:
                return False  # 回调异常按不通过处理（fail-safe）
        return confirm_gate(action=action, risk=risk, auto_approve=self.auto_approve)

    # ── 能力菜单（复用 guard.CapabilityMenu）──────────────────────
    def declare_capability(self, name: str, risk: str = "low", description: str = "") -> None:
        self.menu.declare(name=name, risk=risk, description=description)

    def risk_of(self, name: str) -> Optional[str]:
        return self.menu.risk_of(name)

    def requires_confirm(self, name: str) -> bool:
        return self.menu.requires_confirm(name)

    def as_menu(self) -> dict:
        return self.menu.as_menu()

    # ── 感知门控（复用 guard.PerceptionGate）──────────────────────
    def gate_decide(self, action, cost: float = 0.0, confidence: float = 1.0, **kw):
        return self.gate.decide(action, cost=cost, confidence=confidence, **kw)

    def gate_remaining(self) -> float:
        return self.gate.remaining()

    def __repr__(self) -> str:
        return f"SafetyBrake(auto_approve={self.auto_approve}, menu={len(self.menu.as_menu())}项)"
