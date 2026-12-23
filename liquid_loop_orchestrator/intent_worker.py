"""一次性只读任务 worker：契约 → 预检 → 派发 → 受控执行 → 验收回写。

本模块是“最小闭环”的可复用执行入口（不做常驻消费者、不接 launchd）：

- 只接受 ``auth_level=read`` 且能力/工具在白名单内、带显式结构化工具参数的任务；
  模型自由生成的 shell / 写操作 / 副作用工具在执行前被拒绝。
- 执行结果必须过契约验收门（``OrchestratorCore.complete``）；执行异常、工具 blocked、
  验收失败均进入既有重试状态机，上限 ``MAX_ATTEMPTS``（3 次）。
- 每次状态流转与执行尝试写 JSONL 审计；只记录工具名、参数摘要（路径）与回执状态，
  不记录文件内容/命令输出全文。
- 重启恢复默认不自动重放 ``assigned/running``（可能已有副作用且无幂等保证），
  由 ``OrchestratorCore.recover_interrupted`` 统一置失败，等待显式 retry。

CLI 入口见 ``liquid_loop.cli.intent_run`` / ``intent_bash``。
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from liquid_loop.auction_route import Bid
from liquid_loop.local_controlled_tool_dispatcher import LocalControlledToolDispatcher

from .contract import TaskContract
from .orchestrator import MAX_ATTEMPTS, OrchestratorCore

#: 只读 worker 允许的意图能力（intent_plan 中 read 类标签映射到的能力）。
READONLY_CAPABILITIES = frozenset({
    "reasoning",          # query / discuss / confirm
    "research-ingest",    # source
})
#: 只读 worker 允许的受控工具；写类/代码执行工具一律不在此集合。
READONLY_TOOLS = frozenset({"ltd_file_read"})

#: 各工具允许的结构化参数键（白名单）。
TOOL_ARG_KEYS = {
    "ltd_file_read": frozenset({"path"}),
}


def contract_fingerprint(contract: TaskContract) -> str:
    """契约规范化哈希，供审计/对账。"""
    raw = json.dumps(contract.to_dict(), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def build_readonly_file_contract(
    *,
    path: str,
    workspace_root: str | Path,
    goal: str = "",
    expect_contains: str = "",
    agent_id: str = "local-intent-worker",
    extra_acceptance: Optional[list[str]] = None,
) -> TaskContract:
    """构造一个有界的只读文件读取契约。

    ``path`` 是相对 workspace_root 的路径（或位于其内的绝对路径）；路径逃逸由
    受控分发器的 ``_resolve_path`` 拦截。
    """
    if not isinstance(path, str) or not path.strip():
        raise ValueError("path must be a non-empty string")
    root = Path(workspace_root).resolve()
    acceptance = ["truthy", "contains:content"]
    if expect_contains:
        acceptance.append(f"contains:{expect_contains}")
    if extra_acceptance:
        acceptance.extend(extra_acceptance)
    return TaskContract(
        goal=goal or f"只读读取工作区文件 {path} 的内容并确认读取成功",
        inputs=[str(path)],
        # 注意：安全刹车按副作用关键词做粗匹配且不解析否定式，因此这里的文案
        # 刻意不出现触发词；只读约束的真正强制点是 metadata.auth_level 与
        # 执行器工具/参数白名单（见 ReadOnlyToolExecutor）。
        boundaries=[
            "只读：仅允许读取指定文件；不得写入或改动任何文件，不得发起对外动作或资金动作",
        ],
        acceptance=acceptance,
        stop=["发现需要改变文件状态、发起对外动作或资金动作时立即停止并交回人工"],
        boundary_kind=["tool"],
        metadata={
            "required_capability": "reasoning",
            "auth_level": "read",
            "intent_label": "readonly_file_read",
            "executor_tool": "ltd_file_read",
            "executor_args": {"path": str(path)},
            "agent_id": str(agent_id),
            "workspace_root": str(root),
        },
    )


class WorkerAuditLog:
    """worker JSONL 审计（线程安全；不记录文件内容）。"""

    def __init__(self, path: Optional[str | Path]) -> None:
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, kind: str, **fields: Any) -> None:
        if self.path is None:
            return
        record = {"ts": round(time.time(), 3), "kind": kind, **fields}
        line = json.dumps(record, ensure_ascii=False, default=str)
        with self._lock:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(line + "\n")


class ReadOnlyToolExecutor:
    """把契约中的结构化工具参数映射到受控只读工具。

    任何越权（非 read、能力/工具不在白名单、参数缺键或多余键、分发器 blocked）
    都返回 ``{"ok": False, "error": ...}``，由 worker 决定失败回写；不抛异常出界。
    """

    def __init__(
        self,
        workspace_root: str | Path,
        *,
        allowed_capabilities: frozenset[str] = READONLY_CAPABILITIES,
        allowed_tools: frozenset[str] = READONLY_TOOLS,
        dispatcher: Optional[LocalControlledToolDispatcher] = None,
    ) -> None:
        self.root = Path(workspace_root).resolve()
        self.allowed_capabilities = frozenset(allowed_capabilities)
        self.allowed_tools = frozenset(allowed_tools)
        self.dispatcher = dispatcher or LocalControlledToolDispatcher(str(self.root))

    def preflight(self, task: Any) -> Optional[str]:
        """返回拒绝原因；None 表示可以执行。"""
        meta = getattr(task.contract, "metadata", {}) or {}
        if meta.get("auth_level") != "read":
            return f"auth_level_not_read: {meta.get('auth_level')!r}"
        capability = str(meta.get("required_capability") or "")
        if capability and capability not in self.allowed_capabilities:
            return f"capability_not_allowed: {capability!r}"
        tool = str(meta.get("executor_tool") or "")
        if tool not in self.allowed_tools:
            return f"tool_not_allowed: {tool!r}"
        args = meta.get("executor_args")
        if not isinstance(args, dict) or not args:
            return "missing_executor_args: contract.metadata.executor_args required"
        allowed_keys = TOOL_ARG_KEYS.get(tool, frozenset())
        unknown = set(args) - allowed_keys
        if unknown:
            return f"unknown_tool_args: {sorted(unknown)}"
        for key in allowed_keys:
            if not isinstance(args.get(key), str) or not str(args[key]).strip():
                return f"invalid_tool_arg: {key}"
        return None

    def execute(self, task: Any) -> dict[str, Any]:
        block = self.preflight(task)
        if block:
            return {"ok": False, "error": block, "tool": None, "result": None}
        meta = task.contract.metadata
        tool = str(meta["executor_tool"])
        args = dict(meta["executor_args"])
        try:
            outcome = self.dispatcher.call(tool, args)
        except Exception as exc:  # 分发器理论上不抛；兜底 fail-closed
            return {"ok": False, "error": f"executor_exception: {type(exc).__name__}: {exc}",
                    "tool": tool, "result": None}
        if not isinstance(outcome, dict):
            return {"ok": False, "error": "executor_bad_response", "tool": tool, "result": None}
        return outcome

    @staticmethod
    def args_summary(task: Any) -> dict[str, Any]:
        """审计用参数摘要：只保留路径类标量，绝不带文件内容。"""
        meta = getattr(task.contract, "metadata", {}) or {}
        args = meta.get("executor_args") or {}
        summary: dict[str, Any] = {}
        for key, value in args.items():
            if isinstance(value, (str, int, float, bool)) or value is None:
                summary[key] = value
            else:
                summary[key] = "<non-scalar>"
        return summary


class IntentWorker:
    """一次性执行 worker：消费单个已入队任务并回写终态。

    不做常驻轮询；CLI 每次调用处理一个任务。重启恢复见
    :meth:`recover_interrupted`（默认不自动重放执行中任务）。
    """

    def __init__(
        self,
        *,
        workspace_root: str | Path,
        session_root: Optional[str | Path] = None,
        executor: Optional[ReadOnlyToolExecutor] = None,
        max_attempts: int = MAX_ATTEMPTS,
        bid_agent_id: str = "local-intent-worker",
        audit_path: Optional[str | Path] = None,
        audit: Optional[WorkerAuditLog] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.session_root = Path(session_root) if session_root else None
        self.max_attempts = max(1, int(max_attempts))
        self.bid_agent_id = str(bid_agent_id)
        self.executor = executor or ReadOnlyToolExecutor(self.workspace_root)
        self.audit = audit or WorkerAuditLog(audit_path)
        self._clock = clock
        self.oc = OrchestratorCore(
            session_root=str(self.session_root) if self.session_root else None,
            max_attempts=self.max_attempts,
        )
        self.oc.set_bid_provider(self._bid_provider)
        self._contract_hash = ""

    def _bid_provider(self, task: Any) -> list[Bid]:
        capability = str(task.contract.metadata.get("required_capability") or "")
        if capability in self.executor.allowed_capabilities:
            return [Bid(
                agent_id=self.bid_agent_id,
                declared_capability=capability,
                confidence=0.9,
                bid_value=1.0,
            )]
        return []

    def recover_interrupted(self) -> dict[str, Any]:
        """重启后扫描持久化任务；执行中任务置失败，等待显式 retry。"""
        summary = self.oc.recover_interrupted()
        self.audit.append("recovery_scan", **summary)
        return summary

    def run_contract(
        self,
        contract: TaskContract,
        *,
        plan: Any = None,
    ) -> dict[str, Any]:
        """入队并执行一个契约（或已规划的 plan），返回结构化结果。"""
        self._contract_hash = contract_fingerprint(contract)
        if plan is not None:
            task = self.oc.enqueue_plan(plan)
        else:
            task = self.oc.enqueue(contract)
        tid = task.task_id
        self.audit.append(
            "worker_started",
            task_id=tid,
            contract_hash=self._contract_hash,
            status=task.status,
            auth_level=contract.metadata.get("auth_level"),
            capability=contract.metadata.get("required_capability"),
            tool=contract.metadata.get("executor_tool"),
        )

        if task.status == "failed":  # 契约校验失败等
            return self._outcome(tid, blocked=task.error)

        escalation = self.oc.precheck(tid)
        self.audit.append(
            "precheck",
            task_id=tid,
            escalate=bool(escalation.escalate),
            redlines=list(escalation.redlines),
        )
        task = self.oc.get(tid)
        if escalation.escalate or task.status == "awaiting_confirm":
            self.audit.append("worker_blocked", task_id=tid, reason="awaiting_confirm")
            return self._outcome(tid, blocked="awaiting_confirm")

        # 执行/重试循环；attempt 上限由编排器 retry() 统一裁决（MAX_ATTEMPTS=3）。
        while True:
            task = self.oc.get(tid)
            if task is None:
                break
            if task.status == "pending":
                self.oc.dispatch(tid)
                task = self.oc.get(tid)
                self.audit.append(
                    "dispatch",
                    task_id=tid,
                    attempt=task.attempt,
                    status=task.status,
                    assignee=task.assignee,
                )
            if task.status != "assigned":
                # route_fail_open / max_attempts 等终态
                self.audit.append("dispatch_terminal", task_id=tid, status=task.status,
                                   error=task.error)
                break

            self.oc.mark_running(tid)
            block = self.executor.preflight(task)
            if block:
                # 确定性越权：重试不会改变结果，直接终态失败，不消耗重试轮次。
                self.oc.fail(tid, block, code="executor_preflight")
                self.audit.append("execution_blocked", task_id=tid, reason=block,
                                  args=ReadOnlyToolExecutor.args_summary(task))
                break

            self.audit.append(
                "execution_start",
                task_id=tid,
                attempt=task.attempt,
                tool=task.contract.metadata.get("executor_tool"),
                args=ReadOnlyToolExecutor.args_summary(task),
            )
            try:
                result = self.executor.execute(task)
            except Exception as exc:  # 兜底：异常不炸 worker
                self.oc.fail(tid, f"{type(exc).__name__}: {exc}", code="executor_exception")
                self.audit.append("execution_error", task_id=tid,
                                  error=f"{type(exc).__name__}: {exc}")
            else:
                if not isinstance(result, dict) or not result.get("ok"):
                    err = result.get("error") if isinstance(result, dict) else "non-dict result"
                    self.oc.fail(tid, str(err), code="executor_blocked")
                    self.audit.append("execution_blocked", task_id=tid,
                                      reason=str(err), args=ReadOnlyToolExecutor.args_summary(task))
                    # 工具层确定性拒绝（越权/路径逃逸/参数非法）重试不会改变结果，
                    # 直接终态；验收失败与执行异常仍走重试上限。
                    break
                else:
                    self.oc.complete(tid, result)
                    task = self.oc.get(tid)
                    acceptance = (task.decision or {}).get("acceptance", {})
                    self.audit.append(
                        "acceptance",
                        task_id=tid,
                        passed=bool(acceptance.get("passed")),
                        checks=acceptance.get("checks"),
                    )

            task = self.oc.get(tid)
            if task.status == "done":
                self.audit.append("worker_finished", task_id=tid, status="done",
                                  attempts=task.attempt)
                break
            if task.status != "failed":
                self.audit.append("worker_finished", task_id=tid, status=task.status,
                                  attempts=task.attempt)
                break

            # 失败重试：达到上限时 retry() 置 max_attempts；否则重新派发。
            if task.attempt >= self.max_attempts:
                self.oc.retry(tid)  # 进入 max_attempts 终态
                self.audit.append("worker_finished", task_id=tid, status="failed",
                                  attempts=task.attempt, error="max_attempts")
                break
            self.audit.append("retry", task_id=tid, attempt=task.attempt,
                              error=task.error)
            self.oc.retry(tid)

        return self._outcome(tid)

    def _outcome(self, task_id: str, *, blocked: str = "") -> dict[str, Any]:
        task = self.oc.get(task_id)
        return {
            "task_id": task_id,
            "status": task.status if task else "missing",
            "attempts": task.attempt if task else 0,
            "result": task.result if task else None,
            "error": task.error if task else "task_missing",
            "blocked": blocked,
            "contract_hash": self._contract_hash,
            "audit_path": str(self.audit.path) if self.audit and self.audit.path else None,
        }


def run_once(
    contract: TaskContract,
    *,
    workspace_root: str | Path,
    session_root: Optional[str | Path] = None,
    audit_path: Optional[str | Path] = None,
    max_attempts: int = MAX_ATTEMPTS,
) -> dict[str, Any]:
    """模块级一次性便捷入口（CLI / 探针使用）。"""
    worker = IntentWorker(
        workspace_root=workspace_root,
        session_root=session_root,
        audit_path=audit_path,
        max_attempts=max_attempts,
    )
    return worker.run_contract(contract)
