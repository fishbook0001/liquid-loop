"""受控 bash 适配器：默认拒绝、显式审批（通过/拒绝/超时）、票据校验、审计。

除 allowlist 命中的 echo/sleep 外不启动真实副作用进程；拒绝路径用 monkeypatch
禁止 subprocess.Popen。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from liquid_loop_orchestrator.bash_adapter import (
    BashApprovalGate,
    BashAuditLog,
    BashExecutor,
    command_digest,
)


def _audit_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _executor(tmp_path: Path, **kwargs) -> BashExecutor:
    kwargs.setdefault("workdir", tmp_path)
    kwargs.setdefault("audit_path", tmp_path / "bash-audit.jsonl")
    return BashExecutor(**kwargs)


def test_default_deny_without_allowlist_or_approval(tmp_path: Path, monkeypatch):
    def forbid(*a, **k):
        raise AssertionError("Popen must not be called for denied bash")

    monkeypatch.setattr(
        "liquid_loop_orchestrator.bash_adapter.subprocess.Popen", forbid
    )
    ex = _executor(tmp_path)
    result = ex.execute("touch should-not-run", task_id="t-deny")

    assert result["ok"] is False
    assert result["status"] == "blocked"
    assert result["error"] == "no_approval_callback"
    assert not (tmp_path / "should-not-run").exists()

    rows = _audit_rows(tmp_path / "bash-audit.jsonl")
    blocked = next(r for r in rows if r["kind"] == "bash_blocked")
    assert blocked["reason"] == "no_approval_callback"
    assert blocked["task_id"] == "t-deny"
    assert blocked["digest"]
    # 默认审计不含完整命令文本。
    assert all("should-not-run" not in json.dumps(r, ensure_ascii=False) for r in rows)


def test_allowlist_runs_real_echo(tmp_path: Path):
    ex = _executor(tmp_path, allowlist=("echo",))
    result = ex.execute("echo allowlist-ok", task_id="t-echo")
    assert result["ok"] is True
    assert "allowlist-ok" in result["output"]
    assert "[exit 0" in result["output"]


def test_allowlist_does_not_authorize_chaining(tmp_path: Path, monkeypatch):
    def forbid(*a, **k):
        raise AssertionError("chained command must not reach Popen")

    monkeypatch.setattr(
        "liquid_loop_orchestrator.bash_adapter.subprocess.Popen", forbid
    )
    ex = _executor(tmp_path, allowlist=("echo",))
    result = ex.execute("echo ok; touch chained-marker", task_id="t-chain")
    assert result["ok"] is False
    assert result["error"] == "no_approval_callback"
    assert not (tmp_path / "chained-marker").exists()


def test_approval_approved_runs(tmp_path: Path):
    def approver(tool, context):
        assert context["task_id"] == "t-approve"
        assert context["command"] == "echo approved-ok"
        assert context["command_digest"]
        return {"approved": True, "approver": "human", "reason": "user_approved"}

    ex = _executor(tmp_path, approver=approver)
    result = ex.execute("echo approved-ok", task_id="t-approve")
    assert result["ok"] is True
    assert "approved-ok" in result["output"]
    rows = _audit_rows(tmp_path / "bash-audit.jsonl")
    assert any(r["kind"] == "bash_authorize" and r.get("approver") == "human" for r in rows)


def test_approval_denied_does_not_start_process(tmp_path: Path, monkeypatch):
    def forbid(*a, **k):
        raise AssertionError("Popen must not be called after denial")

    monkeypatch.setattr(
        "liquid_loop_orchestrator.bash_adapter.subprocess.Popen", forbid
    )

    def deny(tool, context):
        return {"approved": False, "code": "user_denied", "reason": "nope"}

    ex = _executor(tmp_path, approver=deny)
    result = ex.execute("touch denied-marker", task_id="t-deny2")
    assert result["ok"] is False
    assert result["error"] == "user_denied"
    assert not (tmp_path / "denied-marker").exists()
    rows = _audit_rows(tmp_path / "bash-audit.jsonl")
    assert any(r["kind"] == "bash_blocked" and r["reason"] == "user_denied" for r in rows)


def test_approval_callback_exception_fails_closed(tmp_path: Path, monkeypatch):
    def forbid(*a, **k):
        raise AssertionError("Popen must not be called when approver raises")

    monkeypatch.setattr(
        "liquid_loop_orchestrator.bash_adapter.subprocess.Popen", forbid
    )

    def broken(tool, context):
        raise RuntimeError("approval service down")

    ex = _executor(tmp_path, approver=broken)
    result = ex.execute("echo x", task_id="t-broken")
    assert result["error"] == "approval_callback_error"


def test_approval_timeout_fails_closed(tmp_path: Path, monkeypatch):
    def forbid(*a, **k):
        raise AssertionError("Popen must not be called on approval timeout")

    monkeypatch.setattr(
        "liquid_loop_orchestrator.bash_adapter.subprocess.Popen", forbid
    )

    def slow_approver(tool, context):
        time.sleep(1.0)
        return {"approved": True}

    ex = _executor(tmp_path, approver=slow_approver, approval_timeout_s=0.05)
    t0 = time.time()
    result = ex.execute("echo timeout", task_id="t-timeout")
    elapsed = time.time() - t0
    assert elapsed < 0.5
    assert result["error"] == "approval_timeout"
    rows = _audit_rows(tmp_path / "bash-audit.jsonl")
    assert any(r["reason"] == "approval_timeout" for r in rows)


def test_invalid_timeout_and_empty_command_rejected(tmp_path: Path, monkeypatch):
    def forbid(*a, **k):
        raise AssertionError("Popen must not be called for invalid args")

    monkeypatch.setattr(
        "liquid_loop_orchestrator.bash_adapter.subprocess.Popen", forbid
    )
    ex = _executor(tmp_path)
    assert ex.execute("echo x", timeout_s=0)["error"] == "invalid_timeout"
    assert ex.execute("echo x", timeout_s="soon")["error"] == "invalid_timeout"
    assert ex.execute("   ")["error"] == "empty_command"


def test_timeout_kills_process_group(tmp_path: Path):
    ex = _executor(tmp_path, allowlist=("sleep",))
    result = ex.execute("sleep 5", task_id="t-kill", timeout_s=1)
    assert result["killed"] is True
    assert result["status"] == "timeout_killed"
    assert "[killed after 1s timeout]" in result["output"]


def _issue_approved(gate: BashApprovalGate, *, task_id: str, command: str,
                    workdir: Path, timeout_s: int = 120, clock=None):
    digest = command_digest(task_id, command, str(workdir), timeout_s)
    ticket = gate.issue(task_id=task_id, digest=digest, risk="shell-command")
    gate.decide(ticket.ticket_id, approved=True, approver="human", reason="user_approved")
    return ticket, digest


def test_approval_ticket_binds_task_digest_and_is_single_use(tmp_path: Path):
    gate = BashApprovalGate(ttl_s=300)
    ex = _executor(tmp_path, approval_gate=gate)
    ticket, digest = _issue_approved(gate, task_id="t-ticket", command="echo ticket-ok",
                                     workdir=tmp_path)

    first = ex.execute("echo ticket-ok", task_id="t-ticket")
    assert first["ok"] is True
    assert "ticket-ok" in first["output"]
    assert ticket.status == "consumed"

    # 同一票据不能二次使用。
    second = ex.execute("echo ticket-ok", task_id="t-ticket")
    assert second["ok"] is False
    assert second["error"] == "approval_ticket_consumed"


def test_approval_ticket_wrong_task_or_digest_rejected(tmp_path: Path):
    gate = BashApprovalGate(ttl_s=300)
    ticket, digest = _issue_approved(gate, task_id="t-a", command="echo a",
                                     workdir=tmp_path)
    now = time.time()
    assert ticket.is_valid_for(task_id="t-b", digest=digest, now=now) is False
    assert ticket.is_valid_for(task_id="t-a", digest="deadbeef", now=now) is False
    assert ticket.is_valid_for(task_id="t-a", digest=digest, now=now) is True


def test_approval_ticket_expiry_and_denial(tmp_path: Path, monkeypatch):
    def forbid(*a, **k):
        raise AssertionError("expired/denied ticket must not run Popen")

    monkeypatch.setattr(
        "liquid_loop_orchestrator.bash_adapter.subprocess.Popen", forbid
    )

    current = {"t": 1000.0}
    gate = BashApprovalGate(ttl_s=10, clock=lambda: current["t"])
    ex = _executor(tmp_path, approval_gate=gate)

    ticket, digest = _issue_approved(gate, task_id="t-exp", command="echo exp",
                                     workdir=tmp_path)
    current["t"] = 1020.0
    result = ex.execute("echo exp", task_id="t-exp")
    assert result["error"] == "approval_ticket_expired"
    assert ticket.status == "expired"

    gate2 = BashApprovalGate(ttl_s=300)
    digest2 = command_digest("t-den", "echo den", str(tmp_path), 120)
    denied = gate2.issue(task_id="t-den", digest=digest2, risk="shell-command")
    gate2.decide(denied.ticket_id, approved=False, approver="human", reason="nope")
    ex2 = _executor(tmp_path, approval_gate=gate2)
    result2 = ex2.execute("echo den", task_id="t-den")
    assert result2["error"] == "approval_denied"


def test_audit_log_includes_ticket_and_approver(tmp_path: Path):
    audit = BashAuditLog(tmp_path / "audit.jsonl")
    gate = BashApprovalGate(ttl_s=300, audit=audit)
    ex = BashExecutor(
        workdir=tmp_path, audit=audit, approval_gate=gate,
    )
    _issue_approved(gate, task_id="t-audit", command="echo audit-ok", workdir=tmp_path)
    result = ex.execute("echo audit-ok", task_id="t-audit")
    assert result["ok"] is True
    rows = _audit_rows(tmp_path / "audit.jsonl")
    auth = next(r for r in rows if r["kind"] == "bash_authorize")
    assert auth["task_id"] == "t-audit"
    assert auth["ticket_id"].startswith("bash-approval-")
    assert auth["approver"] == "human"
    assert any(r["kind"] == "bash_result" and r["exit_code"] == 0 for r in rows)
