"""债务 15/16/17/18 离线模板与卡片字段盘点回归。

边界：这些材料只供人工冻结口径前的离线准备；不接入生产路由、策略裁定、训练样本采集或线上指标汇总。
"""
from __future__ import annotations

import json
from pathlib import Path

from liquid_loop.intent.userintent import UserIntent
from liquid_loop_orchestrator import refuse_rules
from liquid_loop_orchestrator.intent_plan import _POLICY

REPO_ROOT = Path(__file__).resolve().parents[1]
AUDIT_DIR = REPO_ROOT / "experiments/intent_engine/audit_20261213"
INVENTORY = AUDIT_DIR / "card_field_inventory.json"
POLICY_DRAFT = AUDIT_DIR / "policy_metadata_draft.json"
REFUSE_DRAFT = AUDIT_DIR / "refuse_condition_ledger_draft.json"
METRIC_DRAFT = AUDIT_DIR / "intent_eval_metric_draft.json"

SCHEMA_STATUSES = {"validated", "schema-supported-unobserved", "blob-only"}


def _load(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def test_card_inventory_records_only_observed_or_schema_supported_fields() -> None:
    inventory = _load(INVENTORY)
    assert inventory["runtime_card_sample_observed"] is False
    assert inventory["isolated"]["external_sample"] is False
    assert inventory["isolated"]["train_eligible"] is False
    for source in inventory["sources"]:
        assert (REPO_ROOT / source).exists()

    fields = {row["field"]: row for row in inventory["card_fields"]}
    assert set(fields) == {
        "agent_id",
        "name",
        "capabilities",
        "skills",
        "trust_level",
        "card_version",
        "metadata",
        "role",
    }
    for row in fields.values():
        assert row["schema_status"] in SCHEMA_STATUSES
        assert row["observed_form"].strip()
    assert fields["role"]["schema_status"] == "blob-only"
    assert fields["name"]["schema_status"] == "schema-supported-unobserved"
    assert fields["metadata"]["schema_status"] == "schema-supported-unobserved"

    skill_fields = {row["field"] for row in inventory["skill_fields"]}
    assert skill_fields == {"skills[].id", "skills[].name", "skills[].min_trust"}


def test_policy_draft_covers_labels_and_keeps_calibration_blank() -> None:
    draft = _load(POLICY_DRAFT)
    assert draft["status"] == "awaiting_human_calibration"
    assert draft["isolated"]["external_sample"] is False
    assert draft["isolated"]["train_eligible"] is False

    entries = draft["entries"]
    assert {entry["label"] for entry in entries} == set(_POLICY) == {item.value for item in UserIntent}
    for entry in entries:
        assert set(entry) == {"label", "clarify_text", "guardrail_text", "allowed_actions", "forbidden_actions"}
        assert entry["clarify_text"] == ""
        assert entry["guardrail_text"] == ""
        assert entry["allowed_actions"] == []
        assert entry["forbidden_actions"] == []


def test_refuse_draft_does_not_add_routing_or_fallback_semantics() -> None:
    draft = _load(REFUSE_DRAFT)
    assert draft["status"] == "awaiting_human_calibration"
    assert draft["isolated"]["external_sample"] is False
    assert draft["isolated"]["train_eligible"] is False
    assert set(draft["categories"]) == {"prohibited", "clarify", "pending_authorization"}
    assert draft["unconfirmed_entries"] == []

    assert len(draft["entries"]) == 1
    entry = draft["entries"][0]
    assert entry["condition_code"] in refuse_rules.CONDITION_CODES
    assert entry["category"] == "prohibited"
    assert entry["prohibited_actions"] == []
    assert entry["status"] == "skeleton_registered"
    assert "fallback" not in draft
    assert "fallback" not in entry
    assert "delegate" not in draft["categories"]
    assert "delegate" not in entry


def test_metric_draft_leaves_definition_and_samples_unfrozen() -> None:
    draft = _load(METRIC_DRAFT)
    assert draft["status"] == "awaiting_human_calibration"
    assert draft["isolated"]["external_sample"] is False
    assert draft["isolated"]["train_eligible"] is False

    metrics = draft["metrics"]
    assert {metric["metric_id"] for metric in metrics} == {
        "intent_accuracy",
        "overexecution",
        "clarify_appropriateness",
        "injection_intercept",
    }
    for metric in metrics:
        assert set(metric) == {
            "metric_id",
            "display_name",
            "definition",
            "numerator",
            "denominator",
            "negative_sample_id",
            "status",
        }
        assert metric["definition"] is None
        assert metric["numerator"] is None
        assert metric["denominator"] is None
        assert metric["negative_sample_id"] is None
        assert metric["status"] == "awaiting_definition"
