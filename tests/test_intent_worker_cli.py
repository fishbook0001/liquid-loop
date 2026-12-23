"""intent-run / intent-bash 一次性 CLI 入口测试（CliRunner + 临时目录）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from liquid_loop.cli import main


def _invoke(tmp_path: Path, *args: str):
    return CliRunner().invoke(main, list(args), catch_exceptions=False)


def test_intent_run_help_and_dry_run(tmp_path: Path):
    (tmp_path / "hello.txt").write_text("CLI-MARKER-123", encoding="utf-8")
    result = _invoke(
        tmp_path, "intent-run",
        "--read-file", "hello.txt",
        "--workspace-root", str(tmp_path),
        "--dry-run",
        "--state-dir", str(tmp_path / "state"),
    )
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["dry_run"] is True
    assert data["contract"]["metadata"]["executor_tool"] == "ltd_file_read"
    assert data["contract_hash"]


def test_intent_run_real_read_completes(tmp_path: Path):
    (tmp_path / "hello.txt").write_text("CLI-READ-OK", encoding="utf-8")
    result = _invoke(
        tmp_path, "intent-run",
        "--read-file", "hello.txt",
        "--workspace-root", str(tmp_path),
        "--expect-contains", "CLI-READ-OK",
        "--state-dir", str(tmp_path / "state"),
        "--audit-log", str(tmp_path / "audit.jsonl"),
    )
    assert result.exit_code == 0, result.output
    outcome = json.loads(result.output)
    assert outcome["status"] == "done"
    assert "CLI-READ-OK" in json.dumps(outcome["result"], ensure_ascii=False)
    assert (tmp_path / "audit.jsonl").exists()
    assert list((tmp_path / "state" / ".liquid" / "sessions").glob("*.json"))


def test_intent_run_requires_read_file(tmp_path: Path):
    result = _invoke(
        tmp_path, "intent-run",
        "--workspace-root", str(tmp_path),
    )
    assert result.exit_code != 0
    assert "--read-file" in result.output


def test_intent_run_path_escape_fails_closed(tmp_path: Path):
    result = _invoke(
        tmp_path, "intent-run",
        "--read-file", "../outside.txt",
        "--workspace-root", str(tmp_path),
        "--state-dir", str(tmp_path / "state"),
    )
    assert result.exit_code != 0
    assert "outside workspace" in result.output or "failed" in result.output
    assert not (tmp_path.parent / "outside.txt").exists()


def test_intent_bash_default_deny(tmp_path: Path):
    result = _invoke(
        tmp_path, "intent-bash",
        "--command", "touch cli-denied-marker",
        "--workdir", str(tmp_path),
        "--state-dir", str(tmp_path / "bash-state"),
    )
    assert result.exit_code != 0
    assert not (tmp_path / "cli-denied-marker").exists()
    audit = tmp_path / "bash-state" / "bash-audit.jsonl"
    assert audit.exists()
    rows = [json.loads(line) for line in audit.read_text().splitlines() if line.strip()]
    assert any(r.get("reason") == "no_approval_callback" for r in rows)


def test_intent_bash_allowlist_runs(tmp_path: Path):
    result = _invoke(
        tmp_path, "intent-bash",
        "--command", "echo cli-allowlist-ok",
        "--workdir", str(tmp_path),
        "--allow", "echo",
        "--state-dir", str(tmp_path / "bash-state"),
    )
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["ok"] is True
    assert "cli-allowlist-ok" in data["output"]


def test_intent_bash_non_tty_prompt_fails_closed(tmp_path: Path):
    # CliRunner 注入的 stdin 不是 TTY（无 isatty 或返回 False），回调必须 fail-closed。
    result = _invoke(
        tmp_path, "intent-bash",
        "--command", "echo should-not-run",
        "--workdir", str(tmp_path),
        "--approval-mode", "prompt",
        "--state-dir", str(tmp_path / "bash-state"),
    )
    assert result.exit_code != 0
    assert (
        "interactive_approval_requires_tty" in result.output
        or "approval_denied" in result.output
    )
