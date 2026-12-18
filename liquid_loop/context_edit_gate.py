"""上下文编辑门：按预算判定 fit / shrink。

## 输入 / 输出槽位
- 输入：基线与编辑后规模；输出 :class:`EditDecision`（allowed、rule、reason、baseline）。

## 现行判定条件
- fit：允许增长，结果必须落在预算内；shrink：任何增长都拒绝。
- 微小 diff 不计为真实编辑：``TRIVIAL_TOKENS=32``、``TRIVIAL_FRACTION=0.01``。

## 历史与边界依据
- 蒸馏 Context Language Models / 军师 #05 candidate02。
"""

from __future__ import annotations

from dataclasses import dataclass, asdict

TRIVIAL_TOKENS = 32
TRIVIAL_FRACTION = 0.01
RULE_FIT = "fit"
RULE_SHRINK = "shrink"


@dataclass(frozen=True)
class EditDecision:
    """编辑门决策：是否允许、规则、原因及前后对照。"""
    allowed: bool
    rule: str
    reason: str
    baseline: int
    after: int

    def to_dict(self) -> dict:
        return asdict(self)


def apply_edit(before: int, after: int, limit: int, rule: str = RULE_FIT) -> EditDecision:
    """before/after 为 token 数；limit<=0 视为无预算，增长一律拒绝。"""
    if rule not in (RULE_FIT, RULE_SHRINK):
        raise ValueError("rule must be fit or shrink")
    baseline = max(0, int(before))
    nxt = max(0, int(after))
    if nxt <= baseline:
        return EditDecision(True, rule, "shrunk_or_same", baseline, nxt)
    if rule == RULE_SHRINK:
        return EditDecision(False, rule, "shrink_rule_forbids_growth", baseline, nxt)
    if limit and nxt <= int(limit):
        return EditDecision(True, rule, "fits_budget", baseline, nxt)
    return EditDecision(False, rule, "growth_exceeds_budget", baseline, nxt)


def counts_as_real_edit(before: int, after: int, editable_tokens: int | None = None) -> bool:
    """镜像可能因尾换行/同文重写产生零 token 变化；只有足够大的 diff 才算真实编辑。"""
    delta = abs(int(after) - int(before))
    floor = max(TRIVIAL_TOKENS, int(TRIVIAL_FRACTION * max(1, int(editable_tokens or 0))))
    return delta >= floor
