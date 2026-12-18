"""N3 SDD 六阶段状态机：需求澄清到评审的纯逻辑流转。

## 输入 / 输出槽位
- 输入：阶段迁移触发；``confirm_cb`` 注入 spec 确认 / 设计签字回调。
- 输出：当前阶段状态与快照；人工交互由编排层 ask_user 接入。

## 现行判定条件
- 阶段：INQUIRE 反问需求 → SPEC 分块确认 → DESIGN 设计签字 → PLAN 计划含验收 → EXECUTE 执行 →
  REVIEW 多代理互查；REVIEW 不通过回退 EXECUTE。
- 纯逻辑状态机、零依赖；状态快照可配合 liquid_loop.session 落盘。

## 历史与边界依据
- 蒸馏军师调研 #201 sdlc-subagent-drive；执行由外部派发，本模块不跑任务。
"""
from __future__ import annotations

import logging

from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional


class SddStage(Enum):
    """SDD 阶段枚举：inquire / spec / design / plan / execute / review。"""
    INQUIRE = "inquire"   # ① 反问需求
    SPEC = "spec"         # ② spec 分块确认
    DESIGN = "design"     # ③ 设计签字
    PLAN = "plan"         # ④ 计划含验收
    EXECUTE = "execute"   # ⑤ 执行
    REVIEW = "review"     # ⑥ 互查/验收
    DONE = "done"

    def __str__(self) -> str:  # type: ignore[override]
        return self.value


# 合法阶段转换表（只允许明确边；非法回退/跳跃一律拒绝）
_TRANSITIONS: dict[SddStage, set[SddStage]] = {
    SddStage.INQUIRE: {SddStage.SPEC},
    SddStage.SPEC: {SddStage.DESIGN, SddStage.INQUIRE},   # spec 不完整可回澄清
    SddStage.DESIGN: {SddStage.PLAN, SddStage.SPEC},      # 设计未签字可回改 spec
    SddStage.PLAN: {SddStage.EXECUTE, SddStage.DESIGN},   # 计划未批准可回设计
    SddStage.EXECUTE: {SddStage.REVIEW, SddStage.PLAN},   # 执行越界回计划
    SddStage.REVIEW: {SddStage.DONE, SddStage.EXECUTE},   # 验收不过回执行
    SddStage.DONE: set(),
}


@dataclass
class SddDrive:
    """一次工程类任务的六阶段驱动状态机。"""

    task_id: str
    stage: SddStage = SddStage.INQUIRE
    spec_chunks: list[dict] = field(default_factory=list)   # [{text, confirmed}]
    design: str = ""
    design_signed: bool = False
    plan: str = ""
    acceptance: list[str] = field(default_factory=list)
    results: list[dict] = field(default_factory=list)       # [{assignee, summary, confidence}]
    review_notes: list[str] = field(default_factory=list)
    confirm_cb: Optional[Callable[[str], bool]] = None      # 注入人工确认（spec 分块/设计签字）
    on_transition: Optional[Callable[[SddStage, SddStage, str], None]] = None  # 审计留痕钩子

    # ── 阶段推进 ─────────────────────────────────────────────────
    def can_advance(self, to: SddStage) -> bool:
        return to in _TRANSITIONS.get(self.stage, set())

    def advance(self, to: SddStage, note: str = "") -> bool:
        if not self.can_advance(to):
            return False
        prev = self.stage
        # 门禁：SPEC→DESIGN 需 spec 全部确认；DESIGN→PLAN 需签字
        if to == SddStage.DESIGN and prev == SddStage.SPEC and not self.all_spec_confirmed():
            return False
        if to == SddStage.PLAN and prev == SddStage.DESIGN and not self.design_signed:
            return False
        self.stage = to
        if self.on_transition is not None:
            try:
                self.on_transition(prev, to, note)
            except Exception as e:
                logging.getLogger(__name__).warning("transition hook failed: %s", e)
                pass  # 钩子异常不阻断（fail-open）
        return True

    # ── 各阶段数据写入 ───────────────────────────────────────────
    def add_spec_chunk(self, text: str) -> dict:
        confirmed = bool(self.confirm_cb(text)) if self.confirm_cb else False
        chunk = {"text": text, "confirmed": confirmed}
        self.spec_chunks.append(chunk)
        return chunk

    def all_spec_confirmed(self) -> bool:
        return bool(self.spec_chunks) and all(c.get("confirmed") for c in self.spec_chunks)

    def set_design(self, design: str, signed: bool = False) -> None:
        self.design = design
        self.design_signed = signed

    def sign_design(self) -> None:
        self.design_signed = True

    def set_plan(self, plan: str, acceptance: list[str]) -> None:
        self.plan = plan
        self.acceptance = list(acceptance)

    def add_result(self, assignee: str, summary: str, confidence: float = 1.0) -> None:
        self.results.append({"assignee": assignee, "summary": summary, "confidence": confidence})

    def add_review(self, note: str) -> None:
        self.review_notes.append(note)

    # ── 快照（可配合 liquid_loop.session 落盘/恢复）───────────────
    def snapshot(self) -> dict:
        return {
            "task_id": self.task_id,
            "stage": self.stage.value,
            "spec_chunks": list(self.spec_chunks),
            "design": self.design,
            "design_signed": self.design_signed,
            "plan": self.plan,
            "acceptance": list(self.acceptance),
            "results": list(self.results),
            "review_notes": list(self.review_notes),
        }

    @classmethod
    def restore(cls, d: dict) -> "SddDrive":
        sdd = cls(task_id=str(d.get("task_id", "")), confirm_cb=None)
        try:
            sdd.stage = SddStage(d.get("stage", "inquire"))
        except ValueError:
            sdd.stage = SddStage.INQUIRE  # fail-open：未知阶段回落起点
        sdd.spec_chunks = list(d.get("spec_chunks", []))
        sdd.design = str(d.get("design", ""))
        sdd.design_signed = bool(d.get("design_signed", False))
        sdd.plan = str(d.get("plan", ""))
        sdd.acceptance = list(d.get("acceptance", []))
        sdd.results = list(d.get("results", []))
        sdd.review_notes = list(d.get("review_notes", []))
        return sdd

    def __repr__(self) -> str:
        return f"SddDrive(task_id={self.task_id}, stage={self.stage})"
