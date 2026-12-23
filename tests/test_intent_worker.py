"""一次性只读 worker 的闭环、重试上限与重启恢复测试。

全部使用 tmp_path 与内存假执行器；真实文件读取只发生在临时工作区内。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from liquid_loop_orchestrator.contract import TaskContract
from liquid_loop_orchestrator.intent_worker import (
    IntentWorker,
    ReadOnlyToolExecutor,
    build_readonly_file_contract,
    contract_fingerprint,
)
from liquid_loop_orchestrator.orchestrator import MAX_ATTEMPTS, OrchestratorCore


def _write_file(root: Path, name: str = "hello.txt", content: str = "READOK-marker") -> Path:
    p = root / name
    p.write_text(content, encoding="utf-8")
    return p


def _audit_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_readonly_file_read_worker_completes_and_audits(tmp_path: Path):
    _write_file(tmp_path)
    audit = tmp_path / "audit.jsonl"
    worker = IntentWorker(
        workspace_root=tmp_path,
        session_root=tmp_path / "state",
        audit_path=audit,
    )
    contract = build_readonly_file_contract(path="hello.txt", workspace_root=tmp_path)
    outcome = worker.run_contract(contract)

    assert outcome["status"] == "done", outcome
    assert outcome["attempts"] == 1
    assert "READOK-marker" in json.dumps(outcome["result"], ensure_ascii=False)
    assert outcome["contract_hash"] == contract_fingerprint(contract)

    rows = _audit_rows(audit)
    kinds = [r["kind"] for r in rows]
    assert "worker_started" in kinds and "dispatch" in kinds
    assert "execution_start" in kinds and "acceptance" in kinds
    assert "worker_finished" in kinds
    # 审计只记路径摘要，不记文件内容。
    assert all("READOK-marker" not in json.dumps(r, ensure_ascii=False) for r in rows)

    # 状态已持久化（重启扫描可用）。
    sessions = list((tmp_path / "state" / ".liquid" / "sessions").glob("*.json"))
    assert sessions and json.loads(sessions[0].read_text())["checkpoint"]["status"] == "done"


def test_readonly_worker_rejects_path_escape(tmp_path: Path):
    audit = tmp_path / "audit.jsonl"
    worker = IntentWorker(
        workspace_root=tmp_path,
        session_root=tmp_path / "state",
        audit_path=audit,
    )
    contract = build_readonly_file_contract(path="../escape.txt", workspace_root=tmp_path)
    outcome = worker.run_contract(contract)

    assert outcome["status"] == "failed"
    assert "outside workspace" in (outcome["error"] or "")
    assert not (tmp_path.parent / "escape.txt").exists()


def test_preflight_matrix_blocks_non_read_and_unknown_tools(tmp_path: Path):
    executor = ReadOnlyToolExecutor(tmp_path)

    def meta(**overrides):
        base = {
            "auth_level": "read",
            "required_capability": "reasoning",
            "executor_tool": "ltd_file_read",
            "executor_args": {"path": "hello.txt"},
        }
        base.update(overrides)
        return base

    class Task:
        contract = type("C", (), {"metadata": meta()})()

    assert executor.preflight(Task()) is None

    for overrides, expected in [
        ({"auth_level": "local-write"}, "auth_level_not_read"),
        ({"required_capability": "delete-file"}, "capability_not_allowed"),
        ({"executor_tool": "ltd_file_write"}, "tool_not_allowed"),
        ({"executor_args": {}}, "missing_executor_args"),
        ({"executor_args": {"path": "a.txt", "content": "x"}}, "unknown_tool_args"),
        ({"executor_args": {"path": ""}}, "invalid_tool_arg"),
    ]:
        task = type("T", (), {"contract": type("C", (), {"metadata": meta(**overrides)})()})()
        reason = executor.preflight(task)
        assert reason and expected in reason, (overrides, reason)


class _AlwaysAcceptFailExecutor:
    """执行成功但验收必然失败；记录执行次数。"""
    allowed_capabilities = frozenset({"reasoning", "research-ingest"})

    def __init__(self):
        self.calls = 0

    def preflight(self, task):
        return None

    def execute(self, task):
        self.calls += 1
        return {"ok": True, "tool": "ltd_file_read",
                "result": {"path": "hello.txt", "content": "does-not-contain-needle"}}


class _AlwaysRaiseExecutor:
    allowed_capabilities = frozenset({"reasoning", "research-ingest"})

    def __init__(self):
        self.calls = 0

    def preflight(self, task):
        return None

    def execute(self, task):
        self.calls += 1
        raise RuntimeError("boom")


@pytest.mark.parametrize("executor_factory", [_AlwaysAcceptFailExecutor, _AlwaysRaiseExecutor])
def test_failure_retries_until_cap_and_records_audit(tmp_path: Path, executor_factory):
    executor = executor_factory()
    audit = tmp_path / "audit.jsonl"
    worker = IntentWorker(
        workspace_root=tmp_path,
        session_root=tmp_path / "state",
        executor=executor,
        audit_path=audit,
    )
    contract = build_readonly_file_contract(
        path="hello.txt", workspace_root=tmp_path, expect_contains="NEEDLE-9f3a"
    )
    outcome = worker.run_contract(contract)

    assert outcome["status"] == "failed"
    assert outcome["attempts"] == MAX_ATTEMPTS
    assert outcome["error"] == "max_attempts"
    assert executor.calls == MAX_ATTEMPTS

    rows = _audit_rows(audit)
    assert sum(r["kind"] == "retry" for r in rows) == MAX_ATTEMPTS - 1
    assert any(r["kind"] == "worker_finished" and r.get("error") == "max_attempts" for r in rows)


def test_deterministic_preflight_failure_does_not_burn_retries(tmp_path: Path):
    class RecordingExecutor(ReadOnlyToolExecutor):
        def __init__(self, root):
            super().__init__(root)
            self.calls = 0

        def execute(self, task):
            self.calls += 1
            return super().execute(task)

    executor = RecordingExecutor(tmp_path)
    worker = IntentWorker(
        workspace_root=tmp_path,
        session_root=tmp_path / "state",
        executor=executor,
    )
    contract = build_readonly_file_contract(path="hello.txt", workspace_root=tmp_path)
    contract.metadata["auth_level"] = "irreversible"
    outcome = worker.run_contract(contract)

    assert outcome["status"] == "failed"
    assert "auth_level_not_read" in outcome["error"]
    assert executor.calls == 0  # 预检拒绝，未真正执行
    assert outcome["attempts"] == 1  # 确定性拒绝不重试


def test_irreversible_contract_waits_for_confirmation(tmp_path: Path):
    worker = IntentWorker(workspace_root=tmp_path, session_root=tmp_path / "state")
    risky = TaskContract(
        goal="删除临时目录中的旧文件",
        inputs=[str(tmp_path)],
        boundaries=["删除旧文件"],
        acceptance=["truthy"],
        stop=["命中删除关键词立即停止并交回人工"],
        metadata={"required_capability": "reasoning", "auth_level": "irreversible",
                  "executor_tool": "ltd_file_read", "executor_args": {"path": "x"}},
    )
    outcome = worker.run_contract(risky)
    assert outcome["status"] == "awaiting_confirm"
    assert outcome["blocked"] == "awaiting_confirm"


def test_restart_recovery_marks_interrupted_and_preserves_pending(tmp_path: Path):
    state = tmp_path / "state"
    worker = IntentWorker(workspace_root=tmp_path, session_root=state)

    # 任务 A：已派发（assigned），模拟重启时仍在执行。
    c_a = build_readonly_file_contract(path="a.txt", workspace_root=tmp_path)
    t_a = worker.oc.enqueue(c_a)
    worker.oc.precheck(t_a.task_id)
    worker.oc.dispatch(t_a.task_id)
    assert worker.oc.get(t_a.task_id).status == "assigned"

    # 任务 B：尚未派发（pending）。
    c_b = build_readonly_file_contract(path="b.txt", workspace_root=tmp_path)
    t_b = worker.oc.enqueue(c_b)

    # 任务 C：已完成（done），不得被恢复逻辑改动。
    c_c = build_readonly_file_contract(path="c.txt", workspace_root=tmp_path)
    t_c = worker.oc.enqueue(c_c)
    worker.oc.precheck(t_c.task_id)
    worker.oc.dispatch(t_c.task_id)
    worker.oc.complete(t_c.task_id, {"ok": True, "result": {"content": "x"}})
    assert worker.oc.get(t_c.task_id).status == "done"

    # 新进程视角：重新构建 core 并扫描持久化检查点。
    worker2 = IntentWorker(workspace_root=tmp_path, session_root=state)
    summary = worker2.recover_interrupted()

    assert t_a.task_id in summary["interrupted"]
    assert summary["pending"] >= 1
    assert summary["done"] >= 1
    recovered_a = worker2.oc.get(t_a.task_id)
    assert recovered_a.status == "failed"
    assert "interrupted_restart" in recovered_a.error

    # 幂等：第二次扫描不再把它计为 interrupted。
    summary2 = worker2.recover_interrupted()
    assert summary2["interrupted"] == []
    assert summary2["failed"] >= 1

    # 显式重试是允许的恢复路径：retry → 重新派发 → 执行 → 验收。
    worker2.oc.retry(t_a.task_id)
    assert worker2.oc.get(t_a.task_id).status == "assigned"
    (tmp_path / "a.txt").write_text("recovered-content", encoding="utf-8")
    result = worker2.executor.execute(worker2.oc.get(t_a.task_id))
    worker2.oc.complete(t_a.task_id, result)
    assert worker2.oc.get(t_a.task_id).status == "done"


def test_recover_without_session_root_is_noop(tmp_path: Path):
    worker = IntentWorker(workspace_root=tmp_path)
    assert worker.recover_interrupted()["scanned"] == 0
