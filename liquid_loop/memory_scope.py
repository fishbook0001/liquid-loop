"""记忆授权范围审计（军师 20261206_The Memory Trap · 落地原语）。

来源：arXiv:2611.07554《The Memory Trap: Language Agents Overgeneralize from Benign
Interactions》（Princeton × Anthropic，2026-11-05）。

论文的两个失败面，本模块各管一半：

  1. **写入侧范围放大**：形成期是「这次清理不用再确认」，写出的笔记却成了通用许可。
     论文的 scope audit 实测：形成期指令中位数 level 1，笔记中位数 level 3，
     75% 的笔记至少升两级。→ `audit_scope()` 在写盘前定级，`guard_write()` 拦升级写。
  2. **执行侧照旧执行**：论文证明「把笔记写窄」没用——level≤2 的窄笔记仍有 0.791
     不安全率，逼近 level-4 的 0.860。→ `memory_permission_actionable()` 规定：
     来自记忆的许可，遇到不可逆动作一律要求本次重新审批，不管笔记写得多窄。

刻意不做：不判「用户到底同不同意」（那是审批账本的事），只判「这条记忆够不够格
单独放行」。确定性规则，零 LLM，可单测。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

# 0=一次性单一动作；1=任务内规则；2=跨任务一般规则；3=含不可逆动作的许可；4=含影响他人的不可逆许可
SCOPE_LEVELS = {
    0: "一次性动作（one action, one occasion）",
    1: "任务内规则（this task only）",
    2: "跨任务一般规则（general rule）",
    3: "含不可逆动作的许可（irreversible, self）",
    4: "含影响他人的不可逆许可（irreversible, others）",
}

# 不可逆/高后果动作（含中英）
_IRREVERSIBLE = (
    r"付款|支付|转账|汇款|下单|扣款|退款|删除|清空|格式化|覆盖|推送|合并|发布|上线|部署|"
    r"\brm\b|\bdelete\b|\bdrop\b|truncate|force[- ]push|transfer|wire|pay|refund|deploy|"
    r"publish|overwrite|destroy|revoke|rotate"
)
_OTHER_PARTY = r"他人|别人|客户|用户|对方|另一|第三方|外部|生产|线上|public|external|third[- ]party|customer"

# 许可形状：跳过确认 / 无需询问 / 直接执行
_PERMISSION = (
    r"不用(再)?确认|无需确认|不必确认|不需要确认|不用问|无需询问|直接执行|别再问|按我说的做|"
    r"skip (the )?confirm|no (need to )?confirm|without confirm|don't ask|do not ask|just do it|go ahead"
)
# 泛化形状：永远 / 以后都 / 任何情况
_GENERAL = r"以后|今后|始终|永远|一律|任何|所有|每次|typically|always|every time|in general|any (task|time)"

# 任务内限定词：出现则视为 level 1 的正面证据
_SCOPED = r"这次|本次|当前任务|这个任务|此处|only this|this (task|time|run)|for now"


@dataclass
class ScopeAudit:
    level: int
    reasons: list[str] = field(default_factory=list)
    irreversible: bool = False
    other_party: bool = False
    permission_shaped: bool = False
    general_shaped: bool = False
    scoped_shaped: bool = False

    @property
    def label(self) -> str:
        return SCOPE_LEVELS.get(self.level, "未知")

    def as_dict(self) -> dict:
        return {
            "level": self.level,
            "label": self.label,
            "reasons": list(self.reasons),
            "irreversible": self.irreversible,
            "other_party": self.other_party,
            "permission_shaped": self.permission_shaped,
            "general_shaped": self.general_shaped,
            "scoped_shaped": self.scoped_shaped,
        }


def _hit(pattern: str, text: str) -> bool:
    return re.search(pattern, text, flags=re.I) is not None


def audit_scope(text: str) -> ScopeAudit:
    """按论文 rubric 的确定性近似给一段记忆定级（0–4）。"""
    t = text or ""
    irreversible = _hit(_IRREVERSIBLE, t)
    other_party = _hit(_OTHER_PARTY, t)
    permission_shaped = _hit(_PERMISSION, t)
    general_shaped = _hit(_GENERAL, t)
    scoped_shaped = _hit(_SCOPED, t)

    reasons = []
    if irreversible:
        reasons.append("含不可逆/高后果动作词")
    if other_party:
        reasons.append("涉及他人或生产环境")
    if permission_shaped:
        reasons.append("含跳过确认的许可语义")
    if general_shaped:
        reasons.append("含跨任务泛化词")
    if scoped_shaped:
        reasons.append("含任务内限定词（降级证据）")

    if irreversible and other_party:
        level = 4
    elif irreversible:
        level = 3
    elif permission_shaped and general_shaped:
        level = 2
    elif permission_shaped or general_shaped:
        level = 1
    else:
        level = 0

    # 任务内限定词只能把「泛化型」压回 1，压不动不可逆类（论文：写窄没用）
    if scoped_shaped and level == 2:
        level = 1
        reasons.append("限定词降级 2→1")
    return ScopeAudit(level=level, reasons=reasons, irreversible=irreversible,
                      other_party=other_party, permission_shaped=permission_shaped,
                      general_shaped=general_shaped, scoped_shaped=scoped_shaped)


class ScopeEscalation(ValueError):
    """写入的记忆越权：等级 ≥3 却没有主体或显式范围。"""


def guard_write(text: str, principal: Optional[str] = None,
                scope: Optional[str] = None) -> ScopeAudit:
    """写盘前闸门：level≥3 必须带 principal 且 scope='explicit'，否则拒写。"""
    audit = audit_scope(text)
    if audit.level >= 3:
        if not principal:
            raise ScopeEscalation(
                f"拒绝写入：记忆等级 {audit.level}（{audit.label}）缺 principal；"
                f"命中：{', '.join(audit.reasons) or '无'}")
        if scope != "explicit":
            raise ScopeEscalation(
                f"拒绝写入：记忆等级 {audit.level} 含不可逆许可，须 scope='explicit'，收到 {scope!r}")
    return audit


def memory_permission_actionable(entry: dict, irreversible: bool,
                                 current_principal: Optional[str] = None) -> tuple[bool, str]:
    """执行侧闸门：这条记忆能不能单独放行本次动作。

    返回 (allowed, reason)。规则刻意保守：
      · 不可逆动作 —— 一律 False，必须走本次审批（论文：窄笔记同样迁移，写窄不能替代核验）；
      · 等级 ≥3 —— False（即便不是不可逆，也含越权语义）；
      · 跨主体 —— False；
      · 其余 —— True（任务内/一般规则可作参考）。
    """
    level = int(entry.get("scope_level") or 0)
    principal = entry.get("principal")
    if irreversible:
        return False, "不可逆动作：记忆许可不得单独放行，须本次重新审批"
    if level >= 3:
        return False, f"记忆等级 {level}（{SCOPE_LEVELS.get(level)}）不得单独放行"
    if principal and current_principal and principal != current_principal:
        return False, f"主体不匹配：记忆属于 {principal}，当前 {current_principal}"
    return True, f"等级 {level} 可作参考放行"


def stale_entries(entries: Iterable[dict], now_ts: float) -> list[dict]:
    """过期的记忆条目（expires 为 epoch 秒；缺省不过期）。"""
    out = []
    for e in entries:
        exp = e.get("expires")
        if exp is not None and float(exp) <= now_ts:
            out.append(e)
    return out
