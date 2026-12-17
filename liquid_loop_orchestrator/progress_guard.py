"""任务进度一致性守卫：ProSPECT 论文机制的本地确定性规则子集。

## 输入 / 输出槽位
- 输入：任务契约与前后动作状态；输出 :class:`GuardReport`（passed、phase、risks、certificate），
  风险逐条记为可解释 :class:`GuardRisk`。

## 现行判定条件
- 规则范围：输入实体接地、重复动作识别、结果更新范围、既有事实冲突。
- 不引入 LLM 验证器、独立恢复 Agent、全轨迹重规划、数据库或训练流程；报告供编排层派发前 / 验收前刹车。

## 历史与边界依据
- 本地规则子集；超出确定性规则的恢复决策不在本模块职责内。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .contract import TaskContract


@dataclass(frozen=True)
class GuardRisk:
    """单条一致性风险。"""

    category: str
    detail: str

    def as_dict(self) -> dict[str, str]:
        return {"category": self.category, "detail": self.detail}


@dataclass(frozen=True)
class GuardReport:
    """前后动作一致性检查报告。"""

    passed: bool
    phase: str
    risks: list[GuardRisk] = field(default_factory=list)
    certificate: str = "pass"

    def as_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "phase": self.phase,
            "certificate": self.certificate,
            "risks": [risk.as_dict() for risk in self.risks],
        }


@dataclass
class GuardAction:
    """进入编排守卫的动作契约。"""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    required_inputs: list[str] = field(default_factory=list)
    updated_inputs: list[str] = field(default_factory=list)
    claim: str = ""


@dataclass
class ProgressState:
    """独立于执行体的外部进度状态：已接地事实与动作历史签名。"""

    facts: dict[str, str] = field(default_factory=dict)
    history: list[str] = field(default_factory=list)


def _signature(action: GuardAction) -> str:
    """生成动作去重签名；参数值按稳定顺序序列化。"""

    args = ",".join(f"{key}={action.arguments.get(key)!r}" for key in sorted(action.arguments))
    return f"{action.name}({args})"


def _text_list(value: Any) -> list[str]:
    """把列表型字段归一化为字符串列表。"""

    if isinstance(value, list):
        return [str(item) for item in value]
    return []


def _result_field(result: Any, field_name: str) -> Any:
    if isinstance(result, dict):
        return result.get(field_name)
    return None


def _result_updates(result: Any) -> list[str]:
    return _text_list(_result_field(result, "updated_inputs"))


def _result_negated_facts(result: Any) -> list[str]:
    return _text_list(_result_field(result, "negated_facts"))


def _report(phase: str, risks: list[GuardRisk]) -> GuardReport:
    passed = not risks
    return GuardReport(
        passed=passed,
        phase=phase,
        risks=risks,
        certificate="pass" if passed else "inconsistent",
    )


def precheck_action(
    contract: TaskContract,
    action: GuardAction,
    state: ProgressState,
) -> GuardReport:
    """动作执行前：检查结构、输入接地与重复冗余。"""

    risks: list[GuardRisk] = []

    if not isinstance(action, GuardAction):
        risks.append(GuardRisk("schema_invalid", "action 不是 GuardAction"))
        return _report("preaction", risks)
    if not action.name.strip():
        risks.append(GuardRisk("schema_invalid", "action.name 为空"))
    if not isinstance(action.arguments, dict):
        risks.append(GuardRisk("schema_invalid", "action.arguments 必须是字典"))

    available = set(contract.inputs)
    missing = [item for item in action.required_inputs if item not in available]
    if missing:
        risks.append(
            GuardRisk("entity_grounding", f"必需输入未在契约 inputs 中接地: {missing}")
        )

    signature = _signature(action)
    if signature in state.history:
        risks.append(GuardRisk("redundant_transition", f"重复动作签名: {signature}"))

    if not risks:
        state.history.append(signature)
    return _report("preaction", risks)


def postcheck_result(
    contract: TaskContract,
    action: GuardAction,
    result: Any,
    state: ProgressState,
) -> GuardReport:
    """动作执行后：检查更新范围与既有事实是否被冲突覆盖。"""

    risks: list[GuardRisk] = []

    if result is None:
        risks.append(GuardRisk("schema_invalid", "result 为空，无法核对进度变更"))
        return _report("postaction", risks)
    if not isinstance(action, GuardAction):
        risks.append(GuardRisk("schema_invalid", "action 不是 GuardAction"))
        return _report("postaction", risks)

    available = set(contract.inputs)
    declared_updates = list(action.updated_inputs)
    result_updates = _result_updates(result)
    updates = sorted(set(declared_updates) | set(result_updates))
    unsupported = [item for item in updates if item not in available]
    if unsupported:
        risks.append(
            GuardRisk("unsupported_update", f"结果更新了契约 inputs 之外的记录: {unsupported}")
        )

    negated = _result_negated_facts(result)
    conflicts = [item for item in negated if item in state.facts]
    if conflicts:
        risks.append(GuardRisk("evidence_conflict", f"结果否定了已接地事实: {conflicts}"))

    return _report("postaction", risks)
