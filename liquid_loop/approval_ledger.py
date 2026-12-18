"""审批决策账本：可追责的审批状态迁移记录。

## 输入 / 输出槽位
- 一条审批记录字段：ticket_id、session_id、node_id、attempt、approver_id、policy、decision、decided_at。
- 持久化：``<root>/.liquid/approval_ledger.json``；纯标准库、零 LLM。

## 现行判定条件
- 同一 node 的 attempt 单调递增；旧 attempt 的 ticket 再审批 → StaleApproval。
- 审批人不在策略允许集合内 → ApprovalDenied。
- reject / rework 必须带原因，cancel_scope 记为 cancelled_nodes，供上层取消兄弟节点。
- 直推共享分支不是审批通过；必须显式记 bypass，且 gate_bypassed=True。

## 历史与边界依据
- 蒸馏 LoopForge #09（2026-12-03）；审批是状态迁移，不是布尔值。
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

DECISIONS = ("approve", "reject", "rework", "direct_push")
POLICIES = ("restricted", "any_writer", "platform_admin")


class ApprovalError(Exception):
    """审批账本基础错误"""


class ApprovalDenied(ApprovalError):
    """审批人不在策略允许集合内"""


class StaleApproval(ApprovalError):
    """ticket 对应 attempt 已过期，或 ticket 已被处理"""


@dataclass
class ApprovalRecord:
    """审批记录：工单、会话、节点、策略、决策与撤销范围。"""
    ticket_id: str
    session_id: str
    node_id: str
    attempt: int
    policy: str
    action: str = ""
    status: str = "waiting"          # waiting / approved / rejected / reworked / bypassed
    decision: str = ""                # approve / reject / rework / direct_push
    approver_id: str = ""
    reason: str = ""
    cancel_scope: list[str] = field(default_factory=list)
    cancelled_nodes: list[str] = field(default_factory=list)
    gate_bypassed: bool = False
    confidence: float = -1.0          # 完成后 DAG 置信；-1=未估
    grounds: list[str] = field(default_factory=list)  # 有证据支撑的 grounds 节点
    created_at: str = ""
    decided_at: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def estimate_confidence(trajectory) -> dict:
    """把完成轨迹重构成 grounds DAG，给一个确定性置信分（零 LLM）。

    契约:
      in : trajectory = [{id?, summary/thought/action, status?, evidence?, depends_on?}, ...]
       out: {confidence, grounds, edges, unsupported, warnings}
      edge: 空轨迹 / 环 / 失败步骤 → 降置信并列入 unsupported，不返回虚高值。

    这是 DoG 的本地简化版：只做节点/边与证据覆盖，不训练 9 参数校准器。
    """
    try:
        steps = trajectory.get("steps") if isinstance(trajectory, dict) else trajectory
        if not isinstance(steps, list) or not steps:
            return {"confidence": 0.0, "grounds": [], "edges": [],
                    "unsupported": ["empty_trajectory"], "warnings": ["empty"]}

        nodes = []
        for idx, step in enumerate(steps):
            if not isinstance(step, dict):
                step = {"summary": str(step)}
            nid = str(step.get("id") or step.get("node") or f"s{idx}")
            text = str(step.get("summary") or step.get("thought")
                       or step.get("action") or step.get("tool") or "")
            status = str(step.get("status") or "ok").lower()
            evidence = step.get("evidence") or step.get("output") or ""
            nodes.append({"id": nid, "text": text, "status": status,
                          "evidence": bool(str(evidence).strip()), "index": idx})
        by_id = {n["id"]: n for n in nodes}

        edges = []
        for node in nodes:
            step = steps[node["index"]]
            deps = step.get("depends_on")
            if deps is None:
                deps = [node["index"] - 1] if node["index"] > 0 else []
            if isinstance(deps, (int, str)):
                deps = [deps]
            if not isinstance(deps, list):
                deps = []
            for dep in deps:
                if isinstance(dep, int) and 0 <= dep < len(nodes):
                    src = nodes[dep]["id"]
                else:
                    src = str(dep)
                if src in by_id and src != node["id"]:
                    edges.append({"from": src, "to": node["id"]})

        adj: dict[str, list[str]] = {}
        for e in edges:
            adj.setdefault(e["from"], []).append(e["to"])
        color: dict[str, int] = {}
        cyclic = False

        def dfs(u: str) -> bool:
            color[u] = 1
            for v in adj.get(u, []):
                if color.get(v, 0) == 1:
                    return True
                if color.get(v, 0) == 0 and dfs(v):
                    return True
            color[u] = 2
            return False

        for n in by_id:
            if color.get(n, 0) == 0 and dfs(n):
                cyclic = True
                break

        score = 0.9
        grounds = [n["id"] for n in nodes if n["evidence"]]
        unsupported = []
        for n in nodes:
            if n["status"] in ("fail", "failed", "error", "blocked", "timeout"):
                score -= 0.35
                unsupported.append(n["id"])
            elif not n["evidence"]:
                score -= 0.12
                unsupported.append(n["id"])
        if edges:
            score += min(0.05, 0.01 * len(edges))
        if cyclic:
            score = 0.0
            unsupported.append("cycle")
        if nodes and not nodes[-1]["evidence"]:
            score -= 0.22

        warnings = []
        if cyclic:
            warnings.append("grounds_dag_cycle")
        if len(unsupported) > len(nodes) // 2:
            warnings.append("majority_unsupported")
        return {"confidence": round(max(0.0, min(1.0, score)), 3),
                "grounds": grounds, "edges": edges,
                "unsupported": unsupported, "warnings": warnings}
    except Exception as e:
        return {"confidence": 0.0, "grounds": [], "edges": [],
                "unsupported": ["estimation_error"], "warnings": [str(e)]}


def _root_dir(root: Path | None = None) -> Path:
    return Path(root) if root else Path.cwd()


class ApprovalLedger:
    """单文件持久化的审批账本；线程内使用，跨进程靠文件锁由调用方保证。"""

    def __init__(self, root: Path | None = None, clock=time.time):
        self._root = _root_dir(root)
        self._clock = clock
        self._records: dict[str, ApprovalRecord] = {}
        self._active_attempt: dict[str, int] = {}
        self._policy_approvers: dict[str, dict] = {}
        self._load()

    # ── 持久化 ────────────────────────────────────────────────
    def _path(self) -> Path:
        d = self._root / ".liquid"
        d.mkdir(parents=True, exist_ok=True)
        return d / "approval_ledger.json"

    def _load(self) -> None:
        p = self._path()
        if not p.exists():
            return
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        for item in data.get("records", []):
            rec = ApprovalRecord(**item)
            self._records[rec.ticket_id] = rec
        self._active_attempt = {
            str(k): int(v) for k, v in data.get("active_attempt", {}).items()
        }
        self._policy_approvers = {
            str(k): {
                "allowed": list(v.get("allowed", [])),
                "admin": list(v.get("admin", [])),
            }
            for k, v in data.get("policy_approvers", {}).items()
        }

    def _save(self) -> None:
        p = self._path()
        try:
            p.write_text(json.dumps({
                "schema": "liquid-loop.approval-ledger.v1",
                "records": [r.as_dict() for r in self._records.values()],
                "active_attempt": self._active_attempt,
                "policy_approvers": self._policy_approvers,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    # ── 生命周期 ─────────────────────────────────────────────
    def open(self, session_id: str, node_id: str, attempt: int,
             policy: str = "restricted", allowed_approvers: list[str] | None = None,
             admin_approvers: list[str] | None = None,
             cancel_scope: list[str] | None = None,
             action: str = "", confidence: float | None = None,
             grounds: list[str] | None = None) -> ApprovalRecord:
        """开一张待审批 ticket；同一 node 的 attempt 必须单调递增。"""
        if policy not in POLICIES:
            raise ValueError(f"policy 必须是 {POLICIES}，收到 {policy!r}")
        if attempt < 1:
            raise ValueError("attempt 必须 >= 1")
        current = self._active_attempt.get(node_id, 0)
        if attempt <= current:
            raise StaleApproval(
                f"node={node_id} attempt={attempt} 不大于当前 {current}"
            )
        self._active_attempt[node_id] = attempt
        rec = ApprovalRecord(
            ticket_id=f"apv_{uuid.uuid4().hex[:12]}",
            session_id=session_id,
            node_id=node_id,
            attempt=attempt,
            policy=policy,
            action=action,
            status="waiting",
            cancel_scope=list(cancel_scope or []),
            confidence=float(confidence) if confidence is not None else -1.0,
            grounds=list(grounds or []),
            created_at=_now(),
        )
        # 审批人集合不入 record 的持久化字段，避免把身份名单写进审计账本；
        # 用私有 side-table 保存在同一文件中，供 decide 时校验。
        self._records[rec.ticket_id] = rec
        self._policy_approvers[rec.ticket_id] = {
            "allowed": list(allowed_approvers or []),
            "admin": list(admin_approvers or []),
        }
        self._save()
        return rec

    def decide(self, ticket_id: str, approver_id: str, decision: str,
               reason: str = "") -> ApprovalRecord:
        """处理一张 ticket；返回带 approver/attempt/cancelled_nodes 的记录。"""
        rec = self._records.get(ticket_id)
        if rec is None:
            raise ApprovalError(f"ticket 不存在: {ticket_id}")
        if rec.status != "waiting":
            raise StaleApproval(f"ticket 已处理: {ticket_id} status={rec.status}")
        if decision not in ("approve", "reject", "rework"):
            raise ValueError(f"decision 必须是 approve/reject/rework，收到 {decision!r}")
        if rec.attempt != self._active_attempt.get(rec.node_id, 0):
            raise StaleApproval(
                f"ticket attempt={rec.attempt} 已过期，当前 "
                f"{self._active_attempt.get(rec.node_id, 0)}"
            )
        if decision in ("reject", "rework") and not reason.strip():
            raise ValueError("reject/rework 必须带 reason")
        allowed = self._policy_approvers.get(ticket_id, {})
        if not self._approver_allowed(rec.policy, approver_id, allowed):
            raise ApprovalDenied(
                f"approver={approver_id} 不在 policy={rec.policy} 允许集合"
            )
        rec.approver_id = approver_id
        rec.decision = decision
        rec.reason = reason
        rec.decided_at = _now()
        if decision == "approve":
            rec.status = "approved"
        elif decision == "reject":
            rec.status = "rejected"
            rec.cancelled_nodes = list(rec.cancel_scope)
        else:
            rec.status = "reworked"
            rec.cancelled_nodes = list(rec.cancel_scope)
        self._save()
        return rec

    def mark_direct_push(self, session_id: str, node_id: str, actor: str,
                         reason: str, attempt: int | None = None,
                         cancel_scope: list[str] | None = None,
                         action: str = "") -> ApprovalRecord:
        """记录一次绕过审批门的直推；不是 approve，gate_bypassed=True。"""
        if not reason.strip():
            raise ValueError("direct_push 必须带 reason")
        at = attempt or (self._active_attempt.get(node_id, 0) + 1)
        current = self._active_attempt.get(node_id, 0)
        if at <= current:
            raise StaleApproval(f"node={node_id} attempt={at} 不大于当前 {current}")
        self._active_attempt[node_id] = at
        rec = ApprovalRecord(
            ticket_id=f"apv_{uuid.uuid4().hex[:12]}",
            session_id=session_id,
            node_id=node_id,
            attempt=at,
            policy="restricted",
            action=action,
            status="bypassed",
            decision="direct_push",
            approver_id=actor,
            reason=reason,
            cancel_scope=list(cancel_scope or []),
            gate_bypassed=True,
            created_at=_now(),
            decided_at=_now(),
        )
        self._records[rec.ticket_id] = rec
        self._save()
        return rec

    @staticmethod
    def _approver_allowed(policy: str, approver_id: str, allowed: dict) -> bool:
        if policy == "platform_admin":
            return approver_id in allowed.get("admin", [])
        if policy == "restricted":
            return (approver_id in allowed.get("allowed", [])
                    or approver_id in allowed.get("admin", []))
        # any_writer：调用方传入项目可写成员名单，管理员也放行
        return (approver_id in allowed.get("allowed", [])
                or approver_id in allowed.get("admin", []))

    # ── 查询 ─────────────────────────────────────────────────
    def get(self, ticket_id: str) -> ApprovalRecord | None:
        return self._records.get(ticket_id)

    def latest(self, node_id: str) -> ApprovalRecord | None:
        candidates = [r for r in self._records.values() if r.node_id == node_id]
        return max(candidates, key=lambda r: r.attempt, default=None)

    def pending(self, session_id: str | None = None) -> list[ApprovalRecord]:
        rows = [r for r in self._records.values() if r.status == "waiting"]
        if session_id is not None:
            rows = [r for r in rows if r.session_id == session_id]
        return sorted(rows, key=lambda r: r.created_at)

    def history(self, session_id: str | None = None) -> list[ApprovalRecord]:
        rows = list(self._records.values())
        if session_id is not None:
            rows = [r for r in rows if r.session_id == session_id]
        return sorted(rows, key=lambda r: r.created_at)

    def summary(self) -> dict:
        rows = list(self._records.values())
        return {
            "total": len(rows),
            "waiting": sum(1 for r in rows if r.status == "waiting"),
            "approved": sum(1 for r in rows if r.status == "approved"),
            "rejected": sum(1 for r in rows if r.status == "rejected"),
            "reworked": sum(1 for r in rows if r.status == "reworked"),
            "bypassed": sum(1 for r in rows if r.gate_bypassed),
            "nodes": len({r.node_id for r in rows}),
        }
