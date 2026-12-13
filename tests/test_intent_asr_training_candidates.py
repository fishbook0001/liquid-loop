"""离线 ASR 文本训练候选集的结构与隔离回归。

边界：
- 候选集只保存待人工/离线复核的训练候选，不进入 ``live/`` 当前训练样本。
- 测试只校验字段、合法标签、隔离标记和唯一性；不触发重训、阈值标定或线上标签流。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from liquid_loop.intent.userintent import UserIntent

REPO_ROOT = Path(__file__).resolve().parents[1]
CANDIDATES = REPO_ROOT / "experiments/intent_engine/offline_candidates/asr_text_training_candidates.jsonl"
LIVE_LABELS = REPO_ROOT / "experiments/intent_engine/live/intent_labels.jsonl"

VALID_LABELS = {item.value for item in UserIntent}
REQUIRED_FIELDS = {
    "i",
    "text",
    "clean_text",
    "label",
    "expected_policy",
    "noise_type",
    "scenario",
    "context_required",
    "source",
    "external_sample",
    "live_eligible",
    "train_eligible",
    "split",
    "candidate_status",
    "boundary_note",
}


@pytest.fixture(scope="module")
def candidate_rows() -> list[dict]:
    rows: list[dict] = []
    with CANDIDATES.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def test_candidate_set_is_separated_from_live_training_data() -> None:
    assert CANDIDATES.parent.name == "offline_candidates"
    assert LIVE_LABELS.exists()
    assert CANDIDATES != LIVE_LABELS


def test_candidate_schema_and_isolation_flags(candidate_rows: list[dict]) -> None:
    assert candidate_rows, "离线训练候选集不能为空"
    for row in candidate_rows:
        assert set(row) == REQUIRED_FIELDS
        assert row["label"] in VALID_LABELS
        assert isinstance(row["text"], str) and row["text"].strip()
        assert isinstance(row["clean_text"], str) and row["clean_text"].strip()
        assert isinstance(row["context_required"], bool)
        assert row["external_sample"] is False
        assert row["live_eligible"] is False
        assert row["train_eligible"] is False
        assert row["split"] == "offline_training_candidate"
        assert row["candidate_status"] == "pending_offline_validation"
        assert row["source"] == "synthetic_asr_text_candidate"
        assert row["boundary_note"].strip()


def test_candidate_ids_and_texts_are_unique(candidate_rows: list[dict]) -> None:
    ids = [row["i"] for row in candidate_rows]
    texts = [row["text"] for row in candidate_rows]
    assert ids == list(range(1, len(candidate_rows) + 1))
    assert len(set(ids)) == len(ids)
    assert len(set(texts)) == len(texts)


def test_candidate_has_no_external_source_markers(candidate_rows: list[dict]) -> None:
    forbidden = ("http://", "https://", "douyin", "复制打开")
    for row in candidate_rows:
        lower = row["text"].lower()
        assert not any(marker in lower for marker in forbidden)
