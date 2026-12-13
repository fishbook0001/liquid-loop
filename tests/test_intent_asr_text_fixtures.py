"""ASR 文本噪声夹具的离线回归测试。

边界：
- 夹具只覆盖 ASR 之后的文本层；不接入麦克风、降噪、ASR 模型或音频流。
- 样本不进入 live 训练；测试只校验夹具隔离字段、确定性规则与身份透传。
- 同音误写属于分类器输入噪声，本层不猜测同音词对应的真实意图标签。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from liquid_loop.intent.context import Context
from liquid_loop_orchestrator.intent_plan import plan

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "experiments/intent_engine/audit_20261213/asr_text_noise_fixtures.jsonl"

REQUIRED_FIELDS = {
    "i",
    "clean_text",
    "asr_text",
    "noise_type",
    "scenario",
    "context_required",
    "expected_policy",
    "boundary_note",
    "external_sample",
    "train_eligible",
    "source",
    "split",
}
NOISE_TYPES = {"homophone", "inserted_filler", "dropped_word", "segmentation"}
POLICIES = {
    "pending_continue",
    "clarify_missing_object",
    "read_query",
    "expand_context",
    "correct_governance",
    "source_ingest",
    "ops_action",
    "execute_action",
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
    ids: list[int] = []
    clean_texts: list[str] = []
    asr_texts: list[str] = []
    for row in fixture_rows:
        assert set(row) == REQUIRED_FIELDS
        assert row["noise_type"] in NOISE_TYPES
        assert row["expected_policy"] in POLICIES
        assert isinstance(row["context_required"], bool)
        assert row["external_sample"] is False
        assert row["train_eligible"] is False
        assert row["source"] == "synthetic_asr_text"
        assert row["split"] == "fixture"
        assert row["boundary_note"].strip()
        ids.append(row["i"])
        clean_texts.append(row["clean_text"])
        asr_texts.append(row["asr_text"])

    assert ids == list(range(1, len(fixture_rows) + 1))
    assert len(set(ids)) == len(ids)
    assert len(set(clean_texts)) == len(clean_texts)
    assert len(set(asr_texts)) == len(asr_texts)


def test_fixture_has_no_external_source_markers(fixture_rows: list[dict]) -> None:
    forbidden = ("http://", "https://", "douyin.com", "复制打开")
    for row in fixture_rows:
        combined = f"{row['clean_text']} {row['asr_text']}".lower()
        assert not any(marker in combined for marker in forbidden)


def test_pending_continue_asr_text_keeps_context_target(monkeypatch, fixture_rows) -> None:
    row = next(item for item in fixture_rows if item["expected_policy"] == "pending_continue")
    context = Context(pending=["调研这篇论文"])
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("continue", 0.9, {"continue": 0.9}),
    )

    planned = plan(row["asr_text"], cards=[], context=context, agent_id="doubao")

    assert planned.label == "continue"
    assert planned.context["target"] == "调研这篇论文"
    assert planned.agent_id == "doubao"
    assert planned.context["agent_id"] == "doubao"
    assert planned.context["missing_task_object"] is False


def test_missing_object_asr_filler_still_clarifies(monkeypatch, fixture_rows) -> None:
    row = next(item for item in fixture_rows if item["expected_policy"] == "clarify_missing_object")
    monkeypatch.setattr(
        "liquid_loop_orchestrator.intent_plan.classify_turn",
        lambda text, matcher=None, context=None: ("query", 0.9, {"query": 0.9}),
    )

    planned = plan(row["asr_text"], cards=[], agent_id="doubao")

    assert planned.context["missing_task_object"] is True
    assert planned.needs_clarification is True
    assert planned.fallback == "clarify"
    assert planned.agent_id == "doubao"
