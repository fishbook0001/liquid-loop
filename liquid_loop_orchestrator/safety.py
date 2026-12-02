"""N4 安全刹车装配 — 复用液环 guard.py 原语，不重复实现。

三红线升级（蒸馏 #198 approval-escalation-gate）：
  低置信(confidence<0.5) ∨ 不可逆(irreversible) ∨ 超预算(over_budget) → 交回人
审批闸：confirm_gate(action, risk, auto_approve) —— 审批是方向盘纠偏，非终止
能力菜单：CapabilityMenu —— 能力声明带风险等级，high 默认需确认
感知门控：PerceptionGate —— 预算/负载/环境锚时效门（因果核心豁免 + fail-open）

本模块只做"装配 + 决策簿记"，全部判定逻辑委托给 liquid_loop.guard。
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
