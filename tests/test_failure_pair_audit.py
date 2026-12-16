"""本地轨迹失败配对审计：确定性只读审计契约测试。"""
from __future__ import annotations

from click.testing import CliRunner

from liquid_loop.failure_pair_audit import (
    LOCAL_MECHANISM_ID,
    LOCAL_MODULE_ID,
    LOCAL_NICKNAME,
    LOCAL_DISPLAY_NAME,
    UPSTREAM_SOURCE,
    local_failure_pair_audit,
)
from liquid_loop.cli import main


def _event(event_id: str, action: str, facts: list[str], state: str = "") -> dict:
    return {
        "id": event_id,
        "action": action,
        "facts": facts,
        "state": state,
        "observation": "",
    }


def test_aligned_pair_reports_first_divergence_and_missing_evidence() -> None:
    success = [
        _event("e1", "read budget", ["预算 30 万"], "status=ready"),
        _event("e2", "draft plan", ["before writing, permission approved"]),
    ]
    failure = [
        _event("e1", "read budget", ["project overview"]),
        _event("e2", "draft plan", ["permission approved"]),
    ]

    result = local_failure_pair_audit(success, failure)

    assert result["ok"] is True
    assert result["aligned"] is True
    assert result["divergence"]["index"] == 0
    assert result["divergence"]["event_id"] == "e1"
    categories = {item["category"] for item in result["missing_fields"]}
    assert "state" in categories or "fact" in categories
    evidence = "\n".join(item["snippet"] for item in result["evidence"])
    assert "预算 30 万" in evidence


def test_missing_trajectory_side_returns_invalid_audit() -> None:
    success = [_event("e1", "run", ["task state=open"])]

    missing_success = local_failure_pair_audit([], success)
    missing_failure = local_failure_pair_audit(success, [])

    assert missing_success["ok"] is False
    assert missing_success["reason"] == "missing_success_trajectory"
    assert missing_failure["ok"] is False
    assert missing_failure["reason"] == "missing_failure_trajectory"


def test_unaligned_event_ids_return_invalid_audit() -> None:
    success = [_event("e1", "run", ["state=open"])]
    failure = [_event("e2", "run", ["state=open"])]

    result = local_failure_pair_audit(success, failure)

    assert result["ok"] is False
    assert result["aligned"] is False
    assert result["reason"] == "event_id_mismatch"


def test_identical_trajectories_return_empty_audit() -> None:
    event = _event("e1", "run", ["state=open"], "status=done")

    result = local_failure_pair_audit([event], [dict(event)])

    assert result["ok"] is True
    assert result["aligned"] is True
    assert result["divergence"] is None
    assert result["evidence"] == []
    assert result["missing_fields"] == []


def test_short_failure_trajectory_flags_missing_event() -> None:
    success = [
        _event("e1", "run", ["state=open"]),
        _event("e2", "finalize", ["result=success"]),
    ]
    failure = [_event("e1", "run", ["state=open"])]

    result = local_failure_pair_audit(success, failure)

    assert result["ok"] is True
    assert result["divergence"]["event_id"] == "e2"
    assert result["divergence"]["reason"] == "missing_failure_event"


def test_naming_metadata_separates_local_module_from_upstream_source() -> None:
    assert LOCAL_MODULE_ID == "ll-local-failure-pair-audit"
    assert LOCAL_MECHANISM_ID == "trajectory-failure-pair-audit"
    assert LOCAL_DISPLAY_NAME == "液环轨迹失败配对审计"
    assert LOCAL_NICKNAME == "配对审计"
    assert UPSTREAM_SOURCE["label"] == "ACON"
    assert UPSTREAM_SOURCE["paper_id"] == "arXiv:2510.00615"
    assert "LoRA 压缩器蒸馏" in UPSTREAM_SOURCE["excluded_upstream_capabilities"]


def test_cli_command_exposes_audit_as_runtime_call_site(tmp_path) -> None:
    success = [_event("e1", "read budget", ["预算 30 万"], "status=ready")]
    failure = [_event("e1", "read budget", ["overview"])]
    runner = CliRunner()

    result = runner.invoke(
        main,
        [
            "junshi-failure-audit",
            "--success",
            '[{"id":"e1","action":"read budget","facts":["预算 30 万"],"state":"status=ready","observation":""}]',
            "--failure",
            '[{"id":"e1","action":"read budget","facts":["overview"],"state":"","observation":""}]',
        ],
    )

    assert result.exit_code == 0, result.output
    assert '"ok": true' in result.output
    assert "预算 30 万" in result.output
