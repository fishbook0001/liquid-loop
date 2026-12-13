"""债务 18：本地卡片 schema 只读校验离线骨架回归。

边界：
- 校验只读卡片契约；不参与意图分类，不改变标签、授权级别或派发路径。
- 不引入外部 MCP 服务、运行时依赖或网络调用；不虚构真实卡片字段。
- schema 非法卡片的动作不得进入候选出价；越界动作在报告中单列。
"""
from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

from liquid_loop_orchestrator import card_schema

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "experiments/intent_engine/audit_20261213/card_schema_fixtures.jsonl"

REQUIRED_FIELDS = {
    "case_id",
    "card",
    "expected_ok",
    "expected_missing_identity",
    "expected_invalid_fields",
    "expected_undeclared_actions",
    "boundary_note",
    "external_sample",
    "train_eligible",
    "source",
    "split",
}


@pytest.fixture(scope="module")
def fixture_rows() -> list[dict]:
    rows: list[dict] = []
    with FIXTURE.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def test_fixture_schema_and_isolation_flags(fixture_rows: list[dict]) -> None:
    assert fixture_rows
    case_ids: list[str] = []
    for row in fixture_rows:
        assert set(row) == REQUIRED_FIELDS
        assert isinstance(row["card"], dict)
        assert isinstance(row["expected_ok"], bool)
        assert row["external_sample"] is False
        assert row["train_eligible"] is False
        assert row["source"] == "synthetic_card_schema"
        assert row["split"] == "fixture"
        assert row["boundary_note"].strip()
        case_ids.append(row["case_id"])
    assert len(set(case_ids)) == len(case_ids)


def test_validator_reports_expected_schema_status(fixture_rows: list[dict]) -> None:
    for row in fixture_rows:
        snapshot = json.dumps(row["card"], ensure_ascii=False)
        report = card_schema.validate_card_schema(row["card"])
        assert report.ok is row["expected_ok"], row["case_id"]
        assert list(report.missing_identity) == row["expected_missing_identity"]
        assert list(report.invalid_fields) == row["expected_invalid_fields"]
        assert list(report.undeclared_actions) == row["expected_undeclared_actions"]
        # 校验不修改输入卡片字典。
        assert json.dumps(row["card"], ensure_ascii=False) == snapshot


def test_valid_card_returns_declared_actions(fixture_rows: list[dict]) -> None:
    good = next(r for r in fixture_rows if r["case_id"] == "good-read-card")
    actions = card_schema.eligible_actions(good["card"])
    assert actions == ["audit-code"]


def test_invalid_card_excludes_all_actions(fixture_rows: list[dict]) -> None:
    for case_id in ("missing-identity-card", "malformed-skills-card"):
        row = next(r for r in fixture_rows if r["case_id"] == case_id)
        assert card_schema.eligible_actions(row["card"]) == []


def test_undeclared_action_excluded_from_eligible(fixture_rows: list[dict]) -> None:
    row = next(r for r in fixture_rows if r["case_id"] == "trust-mismatch-action-card")
    report = card_schema.validate_card_schema(row["card"])
    assert report.ok is True
    assert "push-external" in report.undeclared_actions
    actions = card_schema.eligible_actions(row["card"])
    assert "push-external" not in actions
    assert "read-note" in actions


def test_non_mapping_card_fails_open_without_raise() -> None:
    report = card_schema.validate_card_schema(["not", "a", "dict"])  # type: ignore[arg-type]
    assert report.ok is False
    assert "card_not_mapping" in report.invalid_fields
    assert card_schema.eligible_actions(["not", "a", "dict"]) == []  # type: ignore[arg-type]


def test_validator_uses_stdlib_only() -> None:
    source = inspect.getsource(card_schema)
    import_lines = [line.strip() for line in source.splitlines()
                    if line.strip().startswith(("import ", "from "))]
    assert all("liquid_loop" not in line for line in import_lines)
    assert all("orchestrator" not in line for line in import_lines)
