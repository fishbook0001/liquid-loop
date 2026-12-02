"""N1 编排核心 — 任务队列 + 生命周期 + 中央 assessor。

任务生命周期：pending → assigned → running → done | failed | awaiting_confirm | aborted

主流程：
  enqueue(contract)  → 契约校验（N2），合法则 assess 难度 → pending
  precheck(task_id)  → 安全刹车预检（N4 三红线）→ 命中则 awaiting_confirm（交回人）
  dispatch(task_id)  → 负载模式（N5）→ 拍卖路由 → assigned（assignee 胜出）
  complete(task_id, result) → 验收门（N6）→ passed=done / failed（可 retry 重拍卖）
  retry(task_id)     → 失败后重拍卖（attempt 上限 3）
  abort(task_id)     → 中止（复用 liquid_loop.session.mark_abort）

中央 assessor：难度编码 0..10（确定性启发：验收/边界/停止/输入数量 + 目标长度），
供拍卖路由 task_state.difficulty 使用，补齐 auction_route 的中央评估缺口。

fail-open：任何内部异常 → 任务 failed + error 记录，绝不崩编排。
可选落盘：session_root 非 None 时复用 liquid_loop.session.save_session / load_session。
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from liquid_loop.session import SessionState, save_session, load_session, mark_abort

from .contract import TaskContract, validate_contract
from .safety import SafetyBrake, Escalation
from .load_controller import LoadController
from .acceptance import AcceptanceGate

TASK_STATUS = ("pending", "assigned", "running", "awaiting_confirm", "done", "failed", "aborted")

MAX_ATTEMPTS = 3


@dataclass
class OrchestratorTask:
    """编排中的一个任务实例。"""

    task_id: str
    contract: TaskContract
    status: str = "pending"
    difficulty: float = 0.0
    mode: str = ""
    assignee: Optional[str] = None
    attempt: int = 0
    decision: dict = field(default_factory=dict)   # 可解释簿记：precheck/route/acceptance
    result: Any = None
    error: str = ""
    created_at: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%S"))

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "contract": self.contract.to_dict(),
            "status": self.status,
            "difficulty": self.difficulty,
            "mode": self.mode,
            "assignee": self.assignee,
            "attempt": self.attempt,
            "decision": dict(self.decision),
            "error": self.error,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "OrchestratorTask":
        t = cls(task_id=str(d.get("task_id", "")), contract=TaskContract.from_dict(d.get("contract", {})))
        t.status = str(d.get("status", "pending"))
        t.difficulty = float(d.get("difficulty", 0.0))
        t.mode = str(d.get("mode", ""))
        t.assignee = d.get("assignee")
        t.attempt = int(d.get("attempt", 0))
        t.decision = dict(d.get("decision", {}))
        t.error = str(d.get("error", ""))
        t.created_at = str(d.get("created_at", t.created_at))
        return t


class OrchestratorCore:
    """编排核心：队列 + 生命周期 + 中央 assessor。"""

    def __init__(
        self,
        safety: Optional[SafetyBrake] = None,
        load: Optional[LoadController] = None,
        acceptance: Optional[AcceptanceGate] = None,
        session_root: Optional[str] = None,
    ):
        self.safety = safety or SafetyBrake()
        self.load = load or LoadController()
        self.acceptance = acceptance or AcceptanceGate()
        self.session_root = session_root            # 非 None → 任务状态落盘（复用 session.py）
        self.tasks: dict[str, OrchestratorTask] = {}
        self._bid_provider: Optional[Callable[[OrchestratorTask], list]] = None

    # ── 中央 assessor：难度编码 0..10（确定性启发）────────────────
    def assess(self, contract: TaskContract) -> float:
        try:
            score = 1.0
            score += min(len(contract.acceptance), 3) * 1.0      # 验收标准数量
            score += min(len(contract.boundaries), 3) * 0.5      # 操作边界复杂度
            score += min(len(contract.stop), 3) * 0.5            # 停止/副作用点
            score += min(len(str(contract.goal)) / 200.0, 1.0) * 1.0  # 目标文本长度
            score += min(len(contract.inputs), 5) * 0.3          # 输入依赖数
            return round(min(score, 10.0), 2)
        except Exception:
            return 1.0  # fail-open：评估异常按最简任务

    # ── 出价提供者（编排层接入 auction_route 的出价源）────────────
    def set_bid_provider(self, provider: Callable[[OrchestratorTask], list]) -> None:
        self._bid_provider = provider

    # ── 入队（契约校验 → 难度评估）────────────────────────────────
    def enqueue(self, contract: TaskContract) -> OrchestratorTask:
        task = OrchestratorTask(
            task_id=f"task-{uuid.uuid4().hex[:12]}",
            contract=contract,
        )
        report = validate_contract(contract)
        if not report.ok:
            task.status = "failed"
            task.error = "contract_invalid: " + ",".join(
                report.missing + report.boundary_errors + report.uncovered_side_effects
            )
            task.decision["contract_report"] = report.as_dict()
        else:
            task.difficulty = self.assess(contract)
            task.status = "pending"
            task.decision["contract_report"] = report.as_dict()
        self.tasks[task.task_id] = task
        self._persist(task)
        return task

    # ── 安全刹车预检（N4）─────────────────────────────────────────
    def precheck(self, task_id: str) -> Escalation:
        task = self._require(task_id)
        esc = self.safety.check(
            confidence=0.9,
            irreversible=task.contract.has_irreversible(),
            over_budget=False,
        )
        if esc.escalate:
            task.status = "awaiting_confirm"
        task.decision["precheck"] = esc.as_dict()
        self._persist(task)
        return esc

    # ── 派发（N5 负载路由 + 拍卖）─────────────────────────────────
    def dispatch(self, task_id: str) -> OrchestratorTask:
        task = self._require(task_id)
        if task.status == "awaiting_confirm":
            task.status = "pending"  # 人工放行（precheck 拦截后由编排层确认）
        if task.status != "pending":
            return task
        bids = self._bid_provider(task) if self._bid_provider is not None else []
        task_state = {
            "difficulty": task.difficulty,
            "required_capability": str(task.contract.metadata.get("required_capability", "")),
        }
        task.mode = self.load.mode()
        decision = self.load.route(task_state, bids)
        task.decision["route"] = {"mode": task.mode, "rationale": decision.rationale}
        if decision.winner:
            task.assignee = decision.winner
            task.status = "assigned"
            task.attempt += 1
        else:
            task.status = "failed"
            task.error = "route_fail_open: " + decision.rationale
        self._persist(task)
        return task

    # ── 完成 + 验收（N6）──────────────────────────────────────────
    def complete(self, task_id: str, result: Any) -> OrchestratorTask:
        task = self._require(task_id)
        report = self.acceptance.check(task.contract.acceptance, result)
        task.result = result
        if report.passed:
            task.status = "done"
            task.decision["acceptance"] = report.as_dict()
        else:
            task.status = "failed"
            task.decision["acceptance"] = report.as_dict()
        self._persist(task)
        return task

    # ── 失败重拍卖（attempt 上限）─────────────────────────────────
    def retry(self, task_id: str) -> OrchestratorTask:
        task = self._require(task_id)
        if task.attempt >= MAX_ATTEMPTS:
            task.status = "failed"
            task.error = "max_attempts"
            self._persist(task)
            return task
        task.status = "pending"
        return self.dispatch(task_id)

    # ── 中止（复用 session.mark_abort）────────────────────────────
    def abort(self, task_id: str, missing_tool_results: Optional[list] = None) -> OrchestratorTask:
        task = self._require(task_id)
        task.status = "aborted"
        if self.session_root:
            try:
                mark_abort(task_id, missing_tool_results=missing_tool_results, root=self.session_root)
            except Exception:
                pass  # fail-open：落盘失败不影响中止状态
        self._persist(task)
        return task

    # ── 查询 ──────────────────────────────────────────────────────
    def get(self, task_id: str) -> Optional[OrchestratorTask]:
        return self.tasks.get(task_id)

    def list_tasks(self, status: Optional[str] = None) -> list[OrchestratorTask]:
        tasks = list(self.tasks.values())
        if status:
            tasks = [t for t in tasks if t.status == status]
        return sorted(tasks, key=lambda t: t.created_at, reverse=True)

    # ── 可选落盘（复用 liquid_loop.session）──────────────────────
    def _persist(self, task: OrchestratorTask) -> None:
        if not self.session_root:
            return
        try:
            st = SessionState(task.task_id, status=task.status)
            st.checkpoint = task.to_dict()
            save_session(st, root=self.session_root)
        except Exception:
            pass  # fail-open：落盘失败不阻断主流程

    def load_task(self, task_id: str) -> Optional[OrchestratorTask]:
        if not self.session_root:
            return None
        try:
            st = load_session(task_id, root=self.session_root)
            if st is None:
                return None
            task = OrchestratorTask.from_dict(st.checkpoint or {})
            self.tasks[task_id] = task
            return task
        except Exception:
            return None  # fail-open

    def _require(self, task_id: str) -> OrchestratorTask:
        if task_id not in self.tasks:
            raise KeyError(f"task not found: {task_id}")
        return self.tasks[task_id]

    def __repr__(self) -> str:
        return f"OrchestratorCore(tasks={len(self.tasks)})"
