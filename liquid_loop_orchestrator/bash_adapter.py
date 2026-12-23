"""一次性 worker 使用的受控 bash 执行适配器。

设计边界（与 ``liquid_loop.freehand_local.LocalSession`` 对齐但不耦合交互会话）：

- **默认拒绝**：无 allowlist 命中、无有效审批票据、也无审批回调时，绝不启动子进程。
- **显式审批**：审批回调 fail-closed（异常 / 非 True 决策 / 等待超时均拒绝）；
  票据必须绑定 ``task_id`` 与命令参数摘要（sha256），带过期时间与状态，
  且默认一次性消费（used），防止跨任务、跨参数重放。
- **可审计**：授权决策、票据状态、执行结果追加 JSONL；默认只记录参数摘要与
  脱敏后的短预览，不记录完整命令（命令中可能含密钥），不记录命令输出全文。
- **执行语义复用**：allowlist 匹配 / 风险分类 / 输出截断直接复用
  ``freehand_local`` 的纯函数；进程组 + 超时 SIGKILL 与 ``run_bash`` 同构。

明确不支持（当前最小版本）：

- 审批票据仅存于进程内存，**不跨进程持久化**；worker 退出后需重新审批。
- 不是 shell 解析器 / OS 沙箱；allowlist 是 argv 前缀 + 粗粒度 shell 语法检测，
  与交互式 ``junshi-freehand`` 的既有边界一致。
- 不写 transcript / config / prompt，不依赖 TTY；交互审批由 CLI 层注入回调。
"""
from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from liquid_loop.freehand_local import (
    classify_bash_risk,
    command_matches_bash_allowlist,
    normalize_bash_allowlist,
    truncate_middle,
)
from liquid_loop.output_privacy import scrub_text

# 审批回调签名：(tool_name, context) -> {"approved": bool, ...}
Approver = Callable[[str, dict[str, Any]], dict[str, Any]]

MAX_TIMEOUT_S = 86400
DEFAULT_TIMEOUT_S = 120
PREVIEW_LIMIT = 120


def command_digest(task_id: str, command: str, workdir: str, timeout_s: int) -> str:
    """命令参数摘要：任务 id + 命令 + 工作目录 + 超时的规范化 sha256 前 16 位。"""
    canonical = json.dumps(
        {
            "task_id": str(task_id),
            "command": str(command),
            "workdir": str(workdir),
            "timeout_s": int(timeout_s),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _scrub_preview(command: str) -> str:
    try:
        text, _ = scrub_text(str(command))
    except Exception:
        text = str(command)
    return truncate_middle(text.strip(), PREVIEW_LIMIT)


@dataclass
class ApprovalTicket:
    """一次显式审批的票据；绑定任务与参数摘要，带过期与状态。"""

    ticket_id: str
    task_id: str
    digest: str
    risk: str
    created_at: float
    expires_at: Optional[float] = None
    status: str = "waiting"          # waiting | approved | denied | expired | consumed
    approver: str = ""
    reason: str = ""
    decided_at: Optional[float] = None
    used_at: Optional[float] = None

    def is_valid_for(
        self,
        *,
        task_id: str,
        digest: str,
        now: float,
        consume: bool = False,
    ) -> bool:
        """是否可用于本次执行；``consume=True`` 时校验通过后标记 consumed。"""
        if self.status != "approved":
            return False
        if self.task_id != task_id or self.digest != digest:
            return False
        if self.expires_at is not None and self.expires_at <= now:
            self.status = "expired"
            return False
        if consume:
            self.status = "consumed"
            self.used_at = now
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticket_id": self.ticket_id,
            "task_id": self.task_id,
            "digest": self.digest,
            "risk": self.risk,
            "status": self.status,
            "approver": self.approver,
            "reason": self.reason,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "decided_at": self.decided_at,
            "used_at": self.used_at,
        }


class BashApprovalGate:
    """票据签发 / 决策 / 校验的最小进程内账本。"""

    def __init__(
        self,
        *,
        ttl_s: float = 300.0,
        clock: Callable[[], float] = time.time,
        audit: Optional["BashAuditLog"] = None,
    ) -> None:
        self.ttl_s = float(ttl_s)
        self._clock = clock
        self._audit = audit
        self._tickets: dict[str, ApprovalTicket] = {}
        self._lock = threading.Lock()

    def issue(
        self,
        *,
        task_id: str,
        digest: str,
        risk: str,
        ttl_s: Optional[float] = None,
    ) -> ApprovalTicket:
        now = self._clock()
        ttl = self.ttl_s if ttl_s is None else float(ttl_s)
        ticket = ApprovalTicket(
            ticket_id=f"bash-approval-{hashlib.sha256(f'{task_id}:{digest}:{now}'.encode()).hexdigest()[:12]}",
            task_id=str(task_id),
            digest=digest,
            risk=risk,
            created_at=now,
            expires_at=now + ttl if ttl > 0 else None,
        )
        with self._lock:
            self._tickets[ticket.ticket_id] = ticket
        self._emit("bash_ticket_issued", ticket=ticket.to_dict())
        return ticket

    def decide(
        self,
        ticket_id: str,
        *,
        approved: bool,
        approver: str = "",
        reason: str = "",
    ) -> Optional[ApprovalTicket]:
        with self._lock:
            ticket = self._tickets.get(ticket_id)
            if ticket is None or ticket.status != "waiting":
                return ticket
            ticket.status = "approved" if approved else "denied"
            ticket.approver = str(approver or "")
            ticket.reason = str(reason or "")
            ticket.decided_at = self._clock()
        self._emit("bash_ticket_decided", ticket=ticket.to_dict())
        return ticket

    def find_valid(
        self,
        *,
        task_id: str,
        digest: str,
        consume: bool = True,
    ) -> Optional[ApprovalTicket]:
        """找一条匹配且当前有效的票据；过期/已消费/不匹配返回 None。"""
        now = self._clock()
        with self._lock:
            for ticket in self._tickets.values():
                if ticket.task_id != task_id or ticket.digest != digest:
                    continue
                if ticket.is_valid_for(task_id=task_id, digest=digest, now=now, consume=consume):
                    return ticket
        return None

    def _emit(self, kind: str, **fields: Any) -> None:
        if self._audit is not None:
            self._audit.append(kind, **fields)


class BashAuditLog:
    """JSONL 审计追加器（线程安全；默认只写摘要字段）。"""

    def __init__(self, path: str | Path, *, include_preview: bool = False) -> None:
        self.path = Path(path)
        self.include_preview = include_preview
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, kind: str, **fields: Any) -> None:
        record: dict[str, Any] = {"ts": round(time.time(), 3), "kind": kind}
        for key, value in fields.items():
            if key == "command_preview" and not self.include_preview:
                continue
            record[key] = value
        line = json.dumps(record, ensure_ascii=False, default=str)
        with self._lock:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(line + "\n")


class BashExecutor:
    """一次性 bash 执行器：授权 → 进程组执行 → 结构化回执 + 审计。

    Parameters
    ----------
    workdir:
        默认工作目录；每次执行可覆盖。
    allowlist:
        复用 ``normalize_bash_allowlist`` 的前缀/精确规则。
    approval_gate:
        可选票据账本；提供时优先校验票据。
    approver:
        可选同步审批回调（与 freehand 同构）；在线程中等待，超时 fail-closed。
    approval_timeout_s:
        审批等待秒数；``None`` 表示不等待（回调立即返回的场景），超时按拒绝处理。
    audit_path:
        审计 JSONL 路径；``None`` 表示不写审计文件（仍可注入 audit 实例）。
    """

    def __init__(
        self,
        *,
        workdir: str | Path = ".",
        allowlist: Optional[list[str] | tuple[str, ...]] = None,
        approval_gate: Optional[BashApprovalGate] = None,
        approver: Optional[Approver] = None,
        approval_timeout_s: Optional[float] = None,
        audit_path: Optional[str | Path] = None,
        audit: Optional[BashAuditLog] = None,
        include_preview: bool = False,
        output_max_chars: int = 40000,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.workdir = Path(workdir).expanduser().resolve()
        self.allowlist = normalize_bash_allowlist(allowlist or ())
        self.gate = approval_gate
        self.approver = approver
        self.approval_timeout_s = approval_timeout_s
        self.output_max_chars = output_max_chars
        self._clock = clock
        if audit is not None:
            self.audit = audit
        elif audit_path is not None:
            self.audit = BashAuditLog(audit_path, include_preview=include_preview)
        else:
            self.audit = None

    # ── 授权 ─────────────────────────────────────────────────────
    def _authorize(
        self,
        *,
        command: str,
        task_id: str,
        timeout_s: int,
        workdir: Path,
        digest: str,
        risk: str,
    ) -> tuple[bool, str, dict[str, Any]]:
        """返回 (authorized, denial_code, auth_meta)。绝不抛异常给调用方。"""
        base_meta: dict[str, Any] = {
            "task_id": task_id,
            "digest": digest,
            "risk": risk,
            "workdir": str(workdir),
            "timeout_s": timeout_s,
        }
        if command_matches_bash_allowlist(command, self.allowlist):
            return True, "", {**base_meta, "reason": "allowlist_match", "approver": "allowlist"}

        # 1) 有效票据（任务 id + 参数摘要 + 未过期 + 已批准 + 未消费）
        if self.gate is not None:
            ticket = self.gate.find_valid(task_id=task_id, digest=digest, consume=True)
            if ticket is not None:
                return True, "", {
                    **base_meta,
                    "reason": "approval_ticket",
                    "ticket_id": ticket.ticket_id,
                    "approver": ticket.approver or "ticket",
                }
            existing = self._find_ticket_any(task_id, digest)
            if existing is not None:
                code = {
                    "denied": "approval_denied",
                    "expired": "approval_ticket_expired",
                    "consumed": "approval_ticket_consumed",
                    "waiting": "approval_pending",
                }.get(existing.status, "approval_ticket_invalid")
                return False, code, {**base_meta, "reason": code,
                                     "ticket_id": existing.ticket_id,
                                     "approver": existing.approver}

        # 2) 审批回调（可超时）
        if self.approver is None:
            return False, "no_approval_callback", {**base_meta, "reason": "no_approval_callback"}

        ticket = None
        if self.gate is not None:
            ticket = self.gate.issue(
                task_id=task_id, digest=digest, risk=risk,
                ttl_s=self.approval_timeout_s if self.approval_timeout_s else None,
            )

        decision_box: dict[str, Any] = {}

        def _invoke() -> None:
            try:
                decision_box["decision"] = self.approver("bash", {
                    "task_id": task_id,
                    "command": command,
                    "command_digest": digest,
                    "timeout_s": timeout_s,
                    "workdir": str(workdir),
                    "risk": risk,
                })
            except Exception as exc:  # fail-closed：审批器异常不得放行
                decision_box["error"] = f"{type(exc).__name__}: {exc}"

        thread = threading.Thread(target=_invoke, name="bash-approval", daemon=True)
        thread.start()
        thread.join(self.approval_timeout_s)
        if thread.is_alive():
            if ticket is not None and self.gate is not None:
                self.gate.decide(ticket.ticket_id, approved=False, reason="approval_timeout")
            return False, "approval_timeout", {**base_meta, "reason": "approval_timeout",
                                              "ticket_id": ticket.ticket_id if ticket else None}

        if "error" in decision_box:
            return False, "approval_callback_error", {
                **base_meta,
                "reason": "approval_callback_error",
                "detail": decision_box["error"],
                "ticket_id": ticket.ticket_id if ticket else None,
            }

        decision = decision_box.get("decision")
        if not isinstance(decision, dict) or decision.get("approved") is not True:
            reason = "approval_denied"
            approver = ""
            if isinstance(decision, dict):
                reason = str(decision.get("code") or decision.get("reason") or "approval_denied")
                approver = str(decision.get("approver") or "")
            if ticket is not None and self.gate is not None:
                self.gate.decide(ticket.ticket_id, approved=False, approver=approver, reason=reason)
            return False, reason, {**base_meta, "reason": reason, "approver": approver,
                                  "ticket_id": ticket.ticket_id if ticket else None}

        approver = str(decision.get("approver") or "callback")
        reason = str(decision.get("reason") or "user_approved")
        if ticket is not None and self.gate is not None:
            self.gate.decide(ticket.ticket_id, approved=True, approver=approver, reason=reason)
        return True, "", {
            **base_meta,
            "reason": reason,
            "approver": approver,
            "ticket_id": ticket.ticket_id if ticket else None,
        }

    def _find_ticket_any(self, task_id: str, digest: str) -> Optional[ApprovalTicket]:
        if self.gate is None:
            return None
        with self.gate._lock:
            for ticket in self.gate._tickets.values():
                if ticket.task_id == task_id and ticket.digest == digest:
                    return ticket
        return None

    # ── 执行 ─────────────────────────────────────────────────────
    def execute(
        self,
        command: str,
        *,
        task_id: str = "",
        timeout_s: Optional[int] = None,
        workdir: Optional[str | Path] = None,
    ) -> dict[str, Any]:
        """执行一条 bash 命令；拒绝/超时/异常均返回结构化失败，绝不抛断调用方。"""
        cmd = str(command or "").strip()
        raw_timeout = DEFAULT_TIMEOUT_S if timeout_s is None else timeout_s
        try:
            timeout = int(float(raw_timeout))
        except (TypeError, ValueError):
            return self._deny("invalid_timeout", "timeout_s must be an integer in 1..86400",
                              task_id=task_id, command=cmd, timeout_s=raw_timeout)
        if timeout < 1 or timeout > MAX_TIMEOUT_S:
            return self._deny("invalid_timeout", f"timeout_s out of range: {timeout}",
                              task_id=task_id, command=cmd, timeout_s=timeout)
        if not cmd:
            return self._deny("empty_command", "empty command",
                              task_id=task_id, command=cmd, timeout_s=timeout)

        cwd = Path(workdir).expanduser().resolve() if workdir else self.workdir
        try:
            cwd.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return self._deny("bad_workdir", f"workdir unavailable: {exc}",
                              task_id=task_id, command=cmd, timeout_s=timeout, workdir=str(cwd))

        risk = classify_bash_risk(cmd)
        digest = command_digest(task_id, cmd, str(cwd), timeout)
        authorized, code, meta = self._authorize(
            command=cmd, task_id=task_id, timeout_s=timeout, workdir=cwd,
            digest=digest, risk=risk,
        )
        self._audit("bash_authorize", command=cmd, **meta)
        if not authorized:
            self._audit("bash_blocked", command=cmd, **meta)
            return {
                "ok": False,
                "status": "blocked",
                "error": code,
                "error_detail": meta.get("reason", code),
                "authorization": meta,
                "exit_code": None,
                "output": "",
            }

        t0 = time.time()
        killed = False
        exit_code: Optional[int] = None
        output = ""
        try:
            proc = subprocess.Popen(
                ["bash", "-lc", cmd],
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
            try:
                out_b, _ = proc.communicate(timeout=timeout)
                exit_code = proc.returncode
            except subprocess.TimeoutExpired:
                killed = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                out_b, _ = proc.communicate()
                exit_code = proc.returncode
            output = out_b.decode("utf-8", errors="replace")
        except OSError as exc:
            duration = round(time.time() - t0, 2)
            self._audit("bash_result", command=cmd, task_id=task_id, digest=digest,
                        risk=risk, killed=killed, exit_code=exit_code,
                        duration_s=duration, chars=0, error=str(exc))
            return {
                "ok": False,
                "status": "exec_error",
                "error": "process_spawn_failed",
                "error_detail": str(exc),
                "authorization": meta,
                "exit_code": exit_code,
                "output": "",
                "duration_s": duration,
            }

        duration = round(time.time() - t0, 2)
        shown = truncate_middle(output, self.output_max_chars)
        tail = f"[killed after {timeout}s timeout]" if killed else f"[exit {exit_code}, {duration:.1f}s]"
        shown = (shown.rstrip("\n") + "\n") if shown.strip() else ""
        self._audit("bash_result", command=cmd, task_id=task_id, digest=digest, risk=risk,
                    killed=killed, exit_code=exit_code, duration_s=duration,
                    chars=len(output), approver=meta.get("approver"),
                    ticket_id=meta.get("ticket_id"))
        return {
            "ok": exit_code == 0 and not killed,
            "status": "timeout_killed" if killed else "completed",
            "exit_code": exit_code,
            "killed": killed,
            "duration_s": duration,
            "output": shown + tail,
            "authorization": meta,
            "error": None if (exit_code == 0 and not killed) else "nonzero_exit" if not killed else "timeout_killed",
        }

    def _deny(self, code: str, detail: str, *, task_id: str, command: str,
              timeout_s: Any, workdir: str = "") -> dict[str, Any]:
        meta = {
            "task_id": task_id,
            "digest": command_digest(task_id, command, workdir, int(timeout_s) if isinstance(timeout_s, int) else 0),
            "reason": code,
            "workdir": workdir,
            "timeout_s": timeout_s,
        }
        self._audit("bash_blocked", command=command, **meta)
        return {
            "ok": False,
            "status": "blocked",
            "error": code,
            "error_detail": detail,
            "authorization": meta,
            "exit_code": None,
            "output": "",
        }

    def _audit(self, kind: str, *, command: str, **fields: Any) -> None:
        if self.audit is None:
            return
        # 默认只落参数摘要（digest）；显式开启预览才记录脱敏后的短命令片段。
        if getattr(self.audit, "include_preview", False):
            fields["command_preview"] = _scrub_preview(command)
        self.audit.append(kind, **fields)
