"""结构化意图候选记录：整理规划层已有结果，不重新计算。

## 输入 / 输出槽位
- 输入：标签概率、策略映射、目标对象、前提审计快照。
- 输出：可回溯的 :class:`IntentCandidate`；与代理卡片 Bid 分离。

## 现行判定条件
- 不计算相似度、不调用模型、不改变选中标签、授权级别、出价或 fallback。
- 因果 / 关系边仅作前提审计证据；边类型计数与前提排除原因在口径齐备前不得折算成候选概率。

## 历史与边界依据
- 目标对象标签分组：动作类 execute/continue/expand；confirm 对象是既有待确认事项；query/discuss/source 可选。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

# 需要任务对象的动作类标签；confirm 的对象是既有待确认事项，不与普通动作对象混用。
_ACTION_TARGET_LABELS = frozenset({"execute", "continue", "expand"})
_CONFIRM_TARGET_LABELS = frozenset({"confirm"})
_OPTIONAL_TARGET_LABELS = frozenset({"query", "discuss", "source"})


@dataclass(frozen=True)
class Prerequisite:
    """单个确定性前提条件及其审计证据。"""

    name: str
    satisfied: bool
    reason: str
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "satisfied": self.satisfied,
            "reason": self.reason,
            **self.evidence,
        }


@dataclass(frozen=True)
class IntentCandidate:
    """一个意图候选；与代理卡片 Bid 分离。"""

    label: str
    label_zh: str
    action: str
    auth_level: str
    delegate_ok: bool
    confidence: float
    target: str
    prerequisites: list[Prerequisite]
    evidence: dict[str, Any]
    source: str = "planner_policy"

    @property
    def blocked(self) -> bool:
        """候选前提未满足时为 True；只影响候选簿记，不裁定选中标签。"""
        return any(not item.satisfied for item in self.prerequisites)

    @property
    def blockers(self) -> tuple[str, ...]:
        """未满足前提的稳定名称；按候选内顺序返回，不折算概率。"""
        return tuple(item.name for item in self.prerequisites if not item.satisfied)

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "label_zh": self.label_zh,
            "action": self.action,
            "auth_level": self.auth_level,
            "delegate_ok": self.delegate_ok,
            "confidence": round(float(self.confidence), 3),
            "target": self.target,
            "blocked": self.blocked,
            "blockers": list(self.blockers),
            "prerequisites": [item.to_dict() for item in self.prerequisites],
            "evidence": dict(self.evidence),
            "source": self.source,
        }


def _object_prerequisite(label: str, target: str) -> Prerequisite:
    """对象前提：只判断当前候选标签是否需要 pending / 语句对象。"""

    if label in _ACTION_TARGET_LABELS:
        satisfied = bool(target)
        return Prerequisite(
            "task_object",
            satisfied,
            "pending_target_bound" if satisfied else "missing_task_object",
            {"target": target},
        )
    if label in _CONFIRM_TARGET_LABELS:
        satisfied = bool(target)
        return Prerequisite(
            "pending_approval",
            satisfied,
            "pending_approval_bound" if satisfied else "missing_pending_approval",
            {"target": target},
        )
    if label in _OPTIONAL_TARGET_LABELS:
        return Prerequisite(
            "task_object",
            True,
            "target_optional",
            {"target": target},
        )
    return Prerequisite("task_object", True, "object_not_required", {"target": target})


def _authorization_prerequisite(auth_level: str) -> Prerequisite:
    restricted = auth_level in ("irreversible", "external")
    return Prerequisite(
        "human_confirmation",
        not restricted,
        "confirmation_required" if restricted else "no_restricted_side_effect",
        {"auth_level": auth_level},
    )


def _premise_prerequisite(premise_report: Optional[dict[str, Any]]) -> Prerequisite:
    report = premise_report or {}
    premises = report.get("premises") if isinstance(report, dict) else None
    if not isinstance(premises, dict):
        return Prerequisite("premise", True, "no_premise_state", {})

    excluded = list(premises.get("excluded") or [])
    retained = int(premises.get("retained") or 0)
    satisfied = not excluded
    reason = "excluded_premise_present" if excluded else "premise_retained_or_empty"
    return Prerequisite(
        "premise",
        satisfied,
        reason,
        {"retained": retained, "excluded": excluded, "available": bool(report.get("available"))},
    )


def build_intent_candidates(
    probs: dict[str, float],
    policy: dict[str, tuple[str, str, bool]],
    route_modes: dict[str, str],
    label_zh: dict[str, str],
    target: str,
    premise_report: Optional[dict[str, Any]],
    top_k: int = 3,
) -> list[IntentCandidate]:
    """按概率降序生成结构化候选；未知标签使用保守默认策略。"""

    clean = {
        str(label): float(score)
        for label, score in probs.items()
        if not str(label).startswith("_")
    }
    ordered = sorted(clean.items(), key=lambda item: item[1], reverse=True)[: max(top_k, 0)]
    candidates: list[IntentCandidate] = []

    for label, score in ordered:
        capability, auth_level, delegate_ok = policy.get(
            label, ("general-execute", "local-write", True)
        )
        prerequisites = [
            _object_prerequisite(label, target),
            _authorization_prerequisite(auth_level),
            _premise_prerequisite(premise_report),
        ]
        candidates.append(
            IntentCandidate(
                label=label,
                label_zh=label_zh.get(label, label),
                action=route_modes.get(label, "action"),
                auth_level=auth_level,
                delegate_ok=delegate_ok,
                confidence=score,
                target=target,
                prerequisites=prerequisites,
                evidence={
                    "probability": score,
                    "capability": capability,
                },
            )
        )
    return candidates
