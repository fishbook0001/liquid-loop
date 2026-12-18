"""确定性重放计划：成功轨迹固化为可重放计划。

## 输入 / 输出槽位
- 输入：canonical call trace + 环境锚点 dict；输出：ReplayPlan；重放产生同构调用序列。

## 现行判定条件
- 已解决 session → canonical call trace → ReplayPlan；计划可导出 units / tools / code 三种格式。
- 重放前必须校验环境锚点；锚点漂移或缺失 → ReplayAnchorMismatch，执行器一次都不调用，绝不在漂移环境盲跑。

## 历史与边界依据
- 蒸馏 RoboAgentLab，军师 #03。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field


class ReplayPlanError(ValueError):
    """计划本身不合法（空计划、步骤缺 tool）。"""


class ReplayAnchorMismatch(RuntimeError):
    """环境锚点与计划不一致：显式中止，不降级。"""


@dataclass
class ReplayStep:
    """回放步骤：工具名与参数。"""
    tool: str
    args: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.tool:
            raise ReplayPlanError("step.tool 不能为空")
        self.args = json.loads(json.dumps(self.args, ensure_ascii=False, sort_keys=True, default=str))


@dataclass
class ReplayPlan:
    """回放计划：计划 id、步骤、锚点、来源与格式。"""
    plan_id: str
    steps: list[ReplayStep]
    anchors: dict = field(default_factory=dict)
    source: str = ""
    formats: tuple[str, ...] = ("units", "tools", "code")

    def __post_init__(self) -> None:
        if not self.steps:
            raise ReplayPlanError("空计划不可重放")

    def to_dict(self) -> dict:
        return {
            "plan_id": self.plan_id,
            "source": self.source,
            "anchors": json.loads(json.dumps(self.anchors, ensure_ascii=False, sort_keys=True)),
            "steps": [{"tool": s.tool, "args": s.args} for s in self.steps],
        }

    def export(self, fmt: str):
        """导出三格式：units（行为单元列表）/ tools（tool_calls）/ code（Python 行）。"""
        if fmt not in self.formats:
            raise ReplayPlanError(f"unsupported format: {fmt}")
        if fmt == "units":
            return [{"unit": s.tool, "args": s.args} for s in self.steps]
        if fmt == "tools":
            return {"tool_calls": [{"tool": s.tool, "arguments": s.args} for s in self.steps]}
        return "\n".join(
            f"_tool({s.tool!r}, **{json.dumps(s.args, ensure_ascii=False)})"
            for s in self.steps
        )


def build_plan(plan_id: str, trace: list[dict], anchors: dict | None = None,
               source: str = "") -> ReplayPlan:
    """从 canonical call trace 构造计划。trace 元素：{tool, args}。"""
    steps = [ReplayStep(tool=t.get("tool") or t.get("name") or "", args=t.get("args") or t.get("arguments") or {})
             for t in trace]
    return ReplayPlan(plan_id=plan_id, steps=steps, anchors=anchors or {}, source=source)


def check_anchors(plan: ReplayPlan, current: dict | None) -> None:
    """逐键比对锚点；任一缺失/不一致即抛 ReplayAnchorMismatch。"""
    current = current or {}
    mismatched = {
        k: {"expected": v, "actual": current.get(k, "<missing>")}
        for k, v in plan.anchors.items()
        if current.get(k, "<missing>") != v
    }
    if mismatched:
        raise ReplayAnchorMismatch(
            f"plan {plan.plan_id} 锚点不一致，已中止: {json.dumps(mismatched, ensure_ascii=False)}")


def run_replay(plan: ReplayPlan, executor, current_anchors: dict | None = None,
               effects=None) -> dict:
    """执行计划。先校验锚点，再逐步调用；executor(tool, args) -> dict。

    executor 返回 {"ok": bool, "result": any, "undo": callable?}。
    effects 若提供（ReversibleRegistry），每一步的 undo 会被登记。
    """
    check_anchors(plan, current_anchors)
    results = []
    for idx, step in enumerate(plan.steps):
        out = executor(step.tool, step.args) or {}
        ok = bool(out.get("ok", True))
        results.append({"index": idx, "tool": step.tool, "ok": ok,
                        "result": out.get("result")})
        if effects is not None and out.get("undo"):
            effects.register(f"replay:{plan.plan_id}:{idx}:{step.tool}", out["undo"])
        if not ok:
            return {"plan_id": plan.plan_id, "status": "step_failed",
                    "executed": idx + 1, "results": results}
    return {"plan_id": plan.plan_id, "status": "replayed",
            "executed": len(plan.steps), "results": results}
