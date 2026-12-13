"""复核台账覆盖校验：每条回放未命中都必须有归因、处置和下一步口径。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
REPLAY = REPO_ROOT / "experiments/intent_engine/audit_20261213/fixture_replay.jsonl"
REVIEW = REPO_ROOT / "experiments/intent_engine/audit_20261213/fixture_replay_review.jsonl"

CAUSES = {"prototype_sparse", "context_missing", "boundary_adjacent", "fixture_ambiguity"}
DISPOSITIONS = {"keep_expected", "context_clarify", "boundary_review"}


@pytest.fixture(scope="module")
def replay_rows() -> list[dict]:
    return [json.loads(line) for line in REPLAY.read_text(encoding="utf-8").splitlines() if line.strip()]


@pytest.fixture(scope="module")
def review_rows() -> list[dict]:
    return [json.loads(line) for line in REVIEW.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_review_covers_every_mismatch(replay_rows: list[dict], review_rows: list[dict]) -> None:
    mismatch_ids = {row["i"] for row in replay_rows if not row["match"]}
    review_ids = {row["i"] for row in review_rows}
    assert review_ids == mismatch_ids
    assert len(review_rows) == len(mismatch_ids)


def test_review_fields_are_valid(review_rows: list[dict]) -> None:
    for row in review_rows:
        assert row["cause"] in CAUSES
        assert row["disposition"] in DISPOSITIONS
        assert isinstance(row["rule_ref"], str) and row["rule_ref"].strip()
        assert row["review_evidence"].strip()
        assert row["next_action"].strip()
        assert row["expected"] == row["expected"]
        assert row["predicted"]


def test_context_missing_rows_require_pending_disposition(review_rows: list[dict]) -> None:
    context_rows = [row for row in review_rows if row["cause"] == "context_missing"]
    assert context_rows
    assert all(row["disposition"] == "context_clarify" for row in context_rows)
