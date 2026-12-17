"""N2 任务契约校验器：任务下发前的契约与副作用边界检查。

## 输入 / 输出槽位
- 输入：``TaskContract``（goal / inputs / boundaries / acceptance / stop / boundary_kind / metadata）。
- 输出：校验结果（ok + 缺失项报告）；``has_irreversible``、``uncovered_side_effects`` 供安全刹车复用。
- 三重边界标签：capability（能力）/ knowledge（知识）/ tool（工具）。

## 现行判定条件
- 五项契约：goal、inputs、boundaries、acceptance、stop。
- goal / boundaries / stop 命中副作用关键词时，stop 必须显式声明；未声明 → 校验拒绝下发。
- 纯函数、零依赖；异常返回 ok=False 报告，不抛断编排（fail-open）。

## 历史与边界依据
- 蒸馏军师调研 #205 task-contract；契约定义「执行前」边界，审批闸处理「执行中」的停下确认。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

# 三重边界标签
TRIPLE_BOUNDARIES = ("capability", "knowledge", "tool")

# 高风险副作用关键词：命中即要求 stop 声明；未声明则校验拒绝下发。
SIDE_EFFECT_KEYWORDS = (
    "delete", "rm ", "remove", "overwrite", "format",
    "send", "pay", "purchase", "transfer",
    "删除", "删掉", "删去", "覆盖", "格式化", "发送", "付款", "支付", "清空", "卸载", "转账",
)


@dataclass
class TaskContract:
    """一项可派发任务的完整契约。"""

    goal: str
    inputs: list[str] = field(default_factory=list)        # 允许使用的资料/数据清单
    boundaries: list[str] = field(default_factory=list)    # 操作边界（不能做什么）
    acceptance: list[str] = field(default_factory=list)    # 验收标准（怎么算完成）
    stop: list[str] = field(default_factory=list)          # 停止条件（含副作用触发点）
    boundary_kind: list[str] = field(default_factory=list)  # 每条 boundary 对应三重边界标签
    metadata: dict = field(default_factory=dict)           # 附加信息（required_capability 等）

    # ── 序列化（供编排落盘/跨进程传递）──────────────────────────────
    def to_dict(self) -> dict:
        return {
            "goal": self.goal,
            "inputs": list(self.inputs),
            "boundaries": list(self.boundaries),
            "acceptance": list(self.acceptance),
            "stop": list(self.stop),
            "boundary_kind": list(self.boundary_kind),
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "TaskContract":
        return cls(
            goal=str(d.get("goal", "")),
            inputs=list(d.get("inputs", [])),
            boundaries=list(d.get("boundaries", [])),
            acceptance=list(d.get("acceptance", [])),
            stop=list(d.get("stop", [])),
            boundary_kind=list(d.get("boundary_kind", [])),
            metadata=dict(d.get("metadata", {})),
        )

    # ── 副作用判定（供安全刹车/编排预检复用）─────────────────────────
    def has_irreversible(self) -> bool:
        text = " ".join([self.goal] + list(self.boundaries) + list(self.stop))
        return any(k in text for k in SIDE_EFFECT_KEYWORDS)

    def uncovered_side_effects(self) -> list[str]:
        """stop 未显式声明的副作用关键词（含隐性表达式缺失场景）。"""
        text = " ".join([self.goal] + list(self.boundaries))
        stop_text = " ".join(self.stop)
        hits = []
        for k in SIDE_EFFECT_KEYWORDS:
            if k in text and k not in stop_text:
                hits.append(k)
        return hits

    def __repr__(self) -> str:
        return f"TaskContract(goal={self.goal!r}, acceptance={len(self.acceptance)}条, stop={len(self.stop)}条)"


@dataclass
class ContractReport:
    """校验报告：ok=False 时列出缺项与需人工补的副作用声明。"""

    ok: bool
    missing: list[str] = field(default_factory=list)          # 缺失/为空的可选契约项
    uncovered_side_effects: list[str] = field(default_factory=list)  # 未声明的副作用
    boundary_errors: list[str] = field(default_factory=list)  # 边界标签非法/数量不匹配
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "missing": self.missing,
            "uncovered_side_effects": self.uncovered_side_effects,
            "boundary_errors": self.boundary_errors,
            "warnings": self.warnings,
        }


def validate_contract(contract: TaskContract) -> ContractReport:
    """五项契约完整性 + 副作用声明覆盖 + 三重边界合法性。

    - goal 必填非空；
    - inputs / boundaries / acceptance / stop 允许为空（显式"无"），但副作用命中时必须补齐 stop；
    - boundary_kind 长度须与 boundaries 一致且只含合法标签。
    fail-open：任何异常 → ok=False + 异常说明（不抛断主流程）。
    """
    try:
        missing: list[str] = []
        if not contract.goal or not str(contract.goal).strip():
            missing.append("goal")
        # 空列表视为显式"无"，不算缺失；goal 之外的缺项仅作警告级提示
        boundary_errors: list[str] = []
        if contract.boundary_kind:
            if len(contract.boundary_kind) != len(contract.boundaries):
                boundary_errors.append(
                    f"boundary_kind({len(contract.boundary_kind)}) 与 boundaries({len(contract.boundaries)}) 数量不一致"
                )
            else:
                for i, k in enumerate(contract.boundary_kind):
                    if k not in TRIPLE_BOUNDARIES:
                        boundary_errors.append(f"boundaries[{i}] 标签非法: {k!r}（应 ∈ {TRIPLE_BOUNDARIES}）")

        uncovered = contract.uncovered_side_effects()
        ok = (not missing) and (not uncovered) and (not boundary_errors)
        warnings: list[str] = []
        if not contract.acceptance:
            warnings.append("acceptance 为空：默认按无明确验收执行，建议补充")
        if not contract.inputs:
            warnings.append("inputs 为空：任务无外部输入依赖")
        if contract.boundaries and not contract.boundary_kind:
            warnings.append("boundaries 未标注三重边界标签（capability/knowledge/tool），建议补充")
        return ContractReport(
            ok=ok,
            missing=missing,
            uncovered_side_effects=uncovered,
            boundary_errors=boundary_errors,
            warnings=warnings,
        )
    except Exception as e:  # fail-open
        return ContractReport(ok=False, missing=[], uncovered_side_effects=[], boundary_errors=[], warnings=[f"validate exception: {e}"])
