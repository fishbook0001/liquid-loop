"""债务 15/16/17/18 离线模板与卡片字段盘点回归。

边界：这些材料只供人工冻结口径前的离线准备；不接入生产路由、策略裁定、训练样本采集或线上指标汇总。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from liquid_loop.intent.userintent import UserIntent
from liquid_loop_orchestrator import refuse_rules
from liquid_loop_orchestrator.intent_plan import _POLICY

REPO_ROOT = Path(__file__).resolve().parents[1]
AUDIT_DIR = REPO_ROOT / "experiments/intent_engine/audit_20261213"
INVENTORY = AUDIT_DIR / "card_field_inventory.json"
LEGACY_CARD_INVENTORY = AUDIT_DIR / "legacy_memory_card_inventory.json"
HISTORY_LEDGER_INVENTORY = AUDIT_DIR / "history_ledger_inventory.json"
POLICY_DRAFT = AUDIT_DIR / "policy_metadata_draft.json"
REFUSE_DRAFT = AUDIT_DIR / "refuse_condition_ledger_draft.json"
METRIC_DRAFT = AUDIT_DIR / "intent_eval_metric_draft.json"
RESIDUAL_INVENTORY = AUDIT_DIR / "local_residual_sample_inventory.json"

SCHEMA_STATUSES = {"validated", "schema-supported-unobserved", "blob-only"}


def _load(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def test_card_inventory_records_only_observed_or_schema_supported_fields() -> None:
    inventory = _load(INVENTORY)
    assert inventory["runtime_bid_card_sample_observed"] is False
    assert inventory["legacy_memory_card_sample_observed"] is True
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


def test_legacy_card_inventory_records_schema_gap_without_planner_wiring() -> None:
    inventory = _load(LEGACY_CARD_INVENTORY)
    assert inventory["isolated"]["external_sample"] is False
    assert inventory["isolated"]["train_eligible"] is False
    assert len(inventory["cards"]) == 8
    assert all(card["has_skills"] is False for card in inventory["cards"])

    mismatches = {row["field"]: row for row in inventory["schema_mismatches"]}
    assert mismatches["trust_level"]["debt"] == "18"
    assert mismatches["skills"]["debt"] == "18"
    assert mismatches["endpoints"]["debt"] == "18"


def test_history_ledger_inventory_has_no_direct_textual_fixture_samples() -> None:
    inventory = _load(HISTORY_LEDGER_INVENTORY)
    assert inventory["isolated"]["external_sample"] is False
    assert inventory["isolated"]["train_eligible"] is False
    assert len(inventory["sources"]) == 6
    assert inventory["findings"]["textual_intent_samples"] == 0
    assert all(source["text_sample_present"] is False for source in inventory["sources"])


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


def test_residual_inventory_finds_no_new_intent_or_action_samples() -> None:
    inventory = _load(RESIDUAL_INVENTORY)
    assert inventory["isolated"]["external_sample"] is False
    assert inventory["isolated"]["train_eligible"] is False
    findings = inventory["findings"]
    assert findings["new_labeled_intent_samples"] == 0
    assert findings["new_action_authorization_samples"] == 0
    assert findings["core_internal_labeled_rows"] == 354
    assert findings["parsed_unlabeled_transcript_records"] == 26_593
    assert findings["third_party_analog_files"] == 12

    for transcript in inventory["unlabeled_transcripts"]:
        assert transcript["eligibility"] == "unlabeled_transcript"
        assert transcript["parsed_records"] >= 0

    rejected_metadata = {
        row["eligibility"] for row in inventory["registry_and_queue_metadata"]
    }
    assert rejected_metadata <= {
        "registry_metadata",
        "queue_disposition_metadata",
    }

    for analog in inventory["third_party_fixture_analogs"]:
        assert analog["eligibility"] in {
            "upstream_fixture_analog_only",
            "third_party_scenario_analog_only",
        }
        analog_path = Path(analog["path"])
        if not analog_path.exists():
            # 第三方夹具在仓库外（本地 Fishbook 盘）；CI runner 无此盘时跳过，不阻断门禁
            pytest.skip(f"external fixture absent on CI: {analog_path}")

    for fixture in inventory["existing_offline_fixtures"]:
        assert fixture["eligibility"] == "existing_offline_fixture"
        assert (REPO_ROOT / fixture["path"]).exists()
