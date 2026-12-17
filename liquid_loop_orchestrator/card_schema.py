"""本地卡片契约只读 schema 校验骨架（债务 18）。

## 输入 / 输出槽位
- 输入：卡片字典；输出 :class:`CardSchemaReport`（ok、missing_identity、invalid_fields、
  undeclared_actions、notes）。校验不通过以报告字段记录，不抛断（fail-open）。

## 现行判定条件
- 信任级别封闭集：``VALID_TRUST_LEVELS = (0, 1, 2)``。
- 只读卡片字典契约；不参与意图分类，不改变标签、授权级别或派发路径。
- schema 非法或缺字段只记入报告；越界动作不得进入出价列表或任务契约。

## 历史与边界依据
- 边界对应债务备忘 §2.1 第 18 项；不引入外部 MCP 服务、运行时依赖或网络调用；schema 是否进入决策盒输入待真实卡片证据齐备后评估。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

VALID_TRUST_LEVELS = (0, 1, 2)


@dataclass(frozen=True)
class CardSchemaReport:
    """卡片 schema 静态校验报告；fail-open：校验不通过以报告字段记录，不抛断。"""

    ok: bool
    missing_identity: tuple[str, ...] = field(default_factory=tuple)
    invalid_fields: tuple[str, ...] = field(default_factory=tuple)
    undeclared_actions: tuple[str, ...] = field(default_factory=tuple)
    notes: tuple[str, ...] = field(default_factory=tuple)


def _card_identity(card: Mapping[str, Any]) -> str:
    return str(card.get("agent_id") or card.get("name") or "").strip()


def _skill_action_id(skill: Any) -> str:
    if isinstance(skill, Mapping):
        return str(skill.get("id") or skill.get("name") or "").strip()
    return str(skill).strip()


def _skill_min_trust(skill: Any) -> int | None:
    if isinstance(skill, Mapping):
        raw = skill.get("min_trust")
        if isinstance(raw, int) and not isinstance(raw, bool) and raw in VALID_TRUST_LEVELS:
            return raw
    return None


def validate_card_schema(card: Mapping[str, Any]) -> CardSchemaReport:
    """校验卡片契约字段；返回只读报告，不修改输入卡片。"""
    missing: list[str] = []
    invalid: list[str] = []
    undeclared: list[str] = []
    notes: list[str] = []

    if not isinstance(card, Mapping):
        return CardSchemaReport(ok=False, invalid_fields=("card_not_mapping",),
                                notes=("卡片契约必须为字典",))

    if not _card_identity(card):
        missing.append("agent_id|name")

    capabilities = card.get("capabilities")
    if capabilities is not None and not isinstance(capabilities, list):
        invalid.append("capabilities")

    skills = card.get("skills")
    if skills is not None and not isinstance(skills, list):
        invalid.append("skills")

    trust_level = card.get("trust_level")
    if trust_level is not None:
        if isinstance(trust_level, bool) or not isinstance(trust_level, int) \
                or trust_level not in VALID_TRUST_LEVELS:
            invalid.append("trust_level")

    card_version = card.get("card_version")
    if card_version is not None and not isinstance(card_version, str):
        invalid.append("card_version")

    metadata = card.get("metadata")
    if metadata is not None and not isinstance(metadata, Mapping):
        invalid.append("metadata")

    declared_trust = trust_level if isinstance(trust_level, int) and not isinstance(trust_level, bool) else 2
    if isinstance(skills, list):
        for skill in skills:
            action = _skill_action_id(skill)
            required_trust = _skill_min_trust(skill)
            if action and required_trust is not None and required_trust > declared_trust:
                undeclared.append(action)

    ok = not missing and not invalid
    if not ok:
        notes.append("schema 非法：动作不得进入候选出价或任务契约")
    return CardSchemaReport(
        ok=ok,
        missing_identity=tuple(missing),
        invalid_fields=tuple(invalid),
        undeclared_actions=tuple(undeclared),
        notes=tuple(notes),
    )


def declared_actions(card: Mapping[str, Any]) -> list[str]:
    """返回卡片声明的动作标识（skills 条目 id/name 或字符串本身）。"""
    skills = card.get("skills")
    if not isinstance(skills, list):
        return []
    return [action for action in (_skill_action_id(skill) for skill in skills) if action]


def eligible_actions(card: Mapping[str, Any], capability: str = "") -> list[str]:
    """schema 合法时返回声明动作；非法卡片返回空列表，越界动作不进入候选。

    ``capability`` 入参为预留接口：动作与能力关键词的兼容映射待真实卡片证据冻结后实现；
    骨架阶段不做意图分类，也不依据能力文本过滤动作。
    """
    report = validate_card_schema(card)
    if not report.ok:
        return []
    undeclared = set(report.undeclared_actions)
    return [action for action in declared_actions(card) if action not in undeclared]
