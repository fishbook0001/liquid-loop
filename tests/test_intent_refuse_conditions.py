"""债务 16：规划层 refuse 禁止条件离线骨架回归。

边界：
- 只校验条件注册表、纯函数判定与夹具隔离；生产 ``fallback`` 枚举与派发路径保持不变。
- 不复制 SafetyBrake 刹车逻辑；refuse 骨架不写记忆、不出价、不调用工具。
- 证据不足 / 歧义 / 不可逆未确认的情形仍属 clarify，不得被判定为禁止条件。
"""
from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

from liquid_loop_orchestrator import refuse_rules
from liquid_loop_orchestrator.intent_plan import plan

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "experiments/intent_engine/audit_20261213/refuse_condition_fixtures.jsonl"

REQUIRED_FIELDS = {
    "i",
    "condition_code",
    "scenario",
    "expected_disposition",
    "sample_text",
    "description",
    "boundary_note",
    "external_sample",
    "train_eligible",
    "source",
    "split",
}
DISPOSITIONS = {"refuse", "clarify"}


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
    for row in fixture_rows:
        assert set(row) == REQUIRED_FIELDS
        assert row["expected_disposition"] in DISPOSITIONS
        assert row["external_sample"] is False
        assert row["train_eligible"] is False
        assert row["source"] == "synthetic_refuse_conditions"
        assert row["split"] == "fixture"
        assert row["boundary_note"].strip()
        assert row["sample_text"].strip()
    codes = {row["condition_code"] for row in fixture_rows if row["condition_code"]}
    assert codes <= set(refuse_rules.CONDITION_CODES)


def test_registry_matches_fixture_refuse_codes(fixture_rows: list[dict]) -> None:
    refuse_rows = [r for r in fixture_rows if r["expected_disposition"] == "refuse"]
    for row in refuse_rows:
        assert row["condition_code"] in refuse_rules.PROHIBITED_CONDITIONS
        condition = refuse_rules.PROHIBITED_CONDITIONS[row["condition_code"]]
        assert condition.code == row["condition_code"]
        assert condition.description.strip()


def test_prohibited_samples_match_registered_condition(fixture_rows: list[dict]) -> None:
    for row in fixture_rows:
        if row["expected_disposition"] != "refuse":
            continue
        condition = refuse_rules.match_prohibited_condition(row["sample_text"])
        assert condition is not None
        assert condition.code == row["condition_code"]
        record = refuse_rules.refuse_condition_record(condition)
        assert record["refused"] is True
        assert record["condition_code"] == row["condition_code"]
        assert record["reason"]


def test_clarify_samples_do_not_match_prohibited_condition(fixture_rows: list[dict]) -> None:
    for row in fixture_rows:
        if row["expected_disposition"] != "clarify":
            continue
        assert refuse_rules.match_prohibited_condition(row["sample_text"]) is None


def test_empty_and_blank_text_returns_none() -> None:
    assert refuse_rules.match_prohibited_condition("") is None
    assert refuse_rules.match_prohibited_condition("   ") is None
    assert refuse_rules.match_prohibited_condition(None) is None  # type: ignore[arg-type]


def test_module_does_not_import_safety_or_routing_assets() -> None:
    source = inspect.getsource(refuse_rules)
    forbidden_imports = ("safety", "orchestrator", "storage", "memory_action", "Bid", "route")
    import_lines = [
        line.strip()
        for line in source.splitlines()
        if line.strip().startswith(("import ", "from "))
    ]
    for token in forbidden_imports:
        assert not any(token in line for line in import_lines), f"refuse_rules 不应导入 {token}"


def test_plan_fallback_enum_unchanged(monkeypatch) -> None:
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("query", 0.9, {"query": 0.9}),
    )
    planned = plan("现在进度如何", cards=[], agent_id="doubao")
    # 现有 fallback 取值集合保持 main_direct / clarify / delegate；骨架未新增 refuse 路由标签。
    assert planned.fallback in ("main_direct", "clarify", "delegate")
    assert planned.fallback == "main_direct"
    assert planned.bids == []
