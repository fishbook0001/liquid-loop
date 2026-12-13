"""债务 15：策略话术 / 护栏元数据离线骨架回归。

边界：
- 元数据表 ``_POLICY_METADATA`` 与 ``_POLICY`` 三元组分离；测试只校验只读快照结构、
  缺省为空、快照副本隔离，以及既有策略三元组行为不变。
- 元数据不进入 label、auth_level、delegate_ok、fallback、候选出价或置信度裁定；
  本测试不接入外部话术库，不改变现有派发路径。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from liquid_loop.intent.userintent import UserIntent
from liquid_loop_orchestrator.intent_plan import (
    _POLICY,
    plan,
    policy_metadata,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "experiments/intent_engine/audit_20261213/policy_metadata_fixtures.jsonl"

REQUIRED_FIELDS = {
    "i",
    "label",
    "clarify_text",
    "guardrail_text",
    "allowed_actions",
    "forbidden_actions",
    "metadata_status",
    "boundary_note",
    "external_sample",
    "train_eligible",
    "source",
    "split",
}
METADATA_FIELDS = ("clarify_text", "guardrail_text", "allowed_actions", "forbidden_actions")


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
    labels: list[str] = []
    for row in fixture_rows:
        assert set(row) == REQUIRED_FIELDS
        assert row["label"] in {item.value for item in UserIntent}
        assert row["clarify_text"] == ""
        assert row["guardrail_text"] == ""
        assert row["allowed_actions"] == []
        assert row["forbidden_actions"] == []
        assert row["metadata_status"] == "placeholder_pending_human_draft"
        assert row["external_sample"] is False
        assert row["train_eligible"] is False
        assert row["source"] == "synthetic_policy_metadata"
        assert row["split"] == "fixture"
        assert row["boundary_note"].strip()
        labels.append(row["label"])
    assert labels == [row["label"] for row in fixture_rows]
    assert len(set(labels)) == len(labels)


def test_policy_table_covers_every_intent_label() -> None:
    assert set(_POLICY) == {item.value for item in UserIntent}
    for label in _POLICY:
        meta = policy_metadata(label)
        assert set(meta) == set(METADATA_FIELDS)
        assert meta["clarify_text"] == ""
        assert meta["guardrail_text"] == ""
        assert meta["allowed_actions"] == []
        assert meta["forbidden_actions"] == []


def test_metadata_snapshot_is_independent_copy() -> None:
    meta = policy_metadata("query")
    meta["allowed_actions"].append("write-memory")
    meta["forbidden_actions"].append("external-push")
    again = policy_metadata("query")
    assert again["allowed_actions"] == []
    assert again["forbidden_actions"] == []


def test_unknown_label_returns_empty_default_snapshot() -> None:
    meta = policy_metadata("no-such-label")
    assert meta["clarify_text"] == ""
    assert meta["guardrail_text"] == ""
    assert meta["allowed_actions"] == []
    assert meta["forbidden_actions"] == []


def test_existing_policy_triples_unchanged() -> None:
    # 三元组语义冻结：能力 / 授权级别 / 是否允许委派 不被元数据骨架改动。
    expected: dict[str, tuple[str, str, bool]] = {
        "execute": ("general-execute", "local-write", True),
        "continue": ("general-execute", "local-write", True),
        "confirm": ("reasoning", "read", False),
        "correct": ("memory-governance", "local-write", True),
        "expand": ("general-execute", "local-write", True),
        "query": ("reasoning", "read", False),
        "discuss": ("reasoning", "read", False),
        "reset": ("ops", "irreversible", False),
        "meta": ("workflow-governance", "local-write", True),
        "source": ("research-ingest", "read", True),
    }
    assert dict(_POLICY) == expected


def test_metadata_does_not_leak_into_plan_output(monkeypatch) -> None:
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("query", 0.9, {"query": 0.9}),
    )
    planned = plan("现在什么进度", cards=[], agent_id="doubao")
    assert planned.label == "query"
    assert planned.auth_level == "read"
    assert planned.fallback == "main_direct"
    # 规划结果与契约元数据不携带话术 / 动作边界字段；元数据只读快照由调用方按需读取。
    serialized = planned.as_dict()
    contract_meta = planned.contract.metadata
    for blob in (serialized, contract_meta, {"rationale": planned.rationale, "bids": planned.bids}):
        flat = json.dumps(blob, ensure_ascii=False, default=str)
        assert "clarify_text" not in flat
        assert "guardrail_text" not in flat
        assert "allowed_actions" not in flat
        assert "forbidden_actions" not in flat
