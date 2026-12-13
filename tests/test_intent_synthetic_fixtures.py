"""隔离合成意图夹具的结构回归测试。

边界：
- 夹具只用于离线边界探测与回归，不进入 ``live/`` 训练样本。
- 测试只校验字段、标签合法性、隔离标记和重复文本；不据此标定阈值、重训或改派发策略。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from liquid_loop.intent.userintent import UserIntent

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "experiments/intent_engine/audit_20261213/synthetic_intent_fixtures.jsonl"
LIVE_LABELS = REPO_ROOT / "experiments/intent_engine/live/intent_labels.jsonl"

VALID_LABELS = {item.value for item in UserIntent}
REQUIRED_FIELDS = {
    "i",
    "label",
    "text",
    "source",
    "scenario",
    "context_required",
    "boundary_note",
    "external_sample",
    "train_eligible",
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


def test_fixture_is_not_live_training_data() -> None:
    assert FIXTURE.parent.name == "audit_20261213"
    assert LIVE_LABELS.exists()
    assert FIXTURE != LIVE_LABELS


def test_fixture_schema_and_isolation_flags(fixture_rows: list[dict]) -> None:
    assert fixture_rows, "合成夹具不能为空"
    for row in fixture_rows:
        assert set(row) == REQUIRED_FIELDS
        assert row["label"] in VALID_LABELS
        assert isinstance(row["text"], str) and row["text"].strip()
        assert isinstance(row["context_required"], bool)
        assert row["external_sample"] is False
        assert row["train_eligible"] is False
        assert row["split"] == "fixture"
        assert row["source"] == "synthetic_session_derived"
        assert row["boundary_note"].strip()


def test_fixture_ids_and_texts_are_unique(fixture_rows: list[dict]) -> None:
    ids = [row["i"] for row in fixture_rows]
    texts = [row["text"] for row in fixture_rows]
    assert ids == list(range(1, len(fixture_rows) + 1))
    assert len(set(ids)) == len(ids)
    assert len(set(texts)) == len(texts)


def test_fixture_has_no_external_source_markers(fixture_rows: list[dict]) -> None:
    forbidden = ("http://", "https://", "douyin", "复制打开")
    for row in fixture_rows:
        lower = row["text"].lower()
        assert not any(marker in lower for marker in forbidden)


def test_minority_labels_have_fixture_coverage(fixture_rows: list[dict]) -> None:
    counts: dict[str, int] = {}
    for row in fixture_rows:
        counts[row["label"]] = counts.get(row["label"], 0) + 1
    assert counts["reset"] >= 8
    assert counts["meta"] >= 5
    assert counts["expand"] >= 4
    assert counts["discuss"] >= 4
    assert counts["continue"] >= 4
