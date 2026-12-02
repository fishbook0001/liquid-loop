"""ProAct 三机制落地回归（军师 #04 candidate01–03）。"""
import pytest

from liquid_loop.delivery_gate import DeliveryWindow, decide, push_score
from liquid_loop.idle_anticipator import generate_candidates
from liquid_loop.incremental_acquisition import (
    InsufficientEvidence, Evidence, build_artifact, plan_acquisition,
)


def test_push_score_is_clipped():
    assert push_score(100, 0) == 100
    assert push_score(0, 100) == 0
    assert push_score(80, 20) == 100


def test_delivery_gate_three_tiers():
    assert decide(90, 5).action == "push"
    assert decide(10, 10).action == "queue"
    assert decide(0, 40).action == "store"


def test_delivery_gate_blocking_paths():
    assert decide(95, 0, active_dedupe=True).action == "drop"
    assert decide(95, 0, topic_on_cooldown=True).action == "drop"
    assert decide(95, 0, active_items_per_topic=1).action == "drop"
    assert decide(95, 0, is_user_online=False).action == "queue"


def test_window_allows_only_one_push():
    w = DeliveryWindow()
    assert w.offer(value=90, cost=5).action == "push"
    assert w.offer(value=95, cost=0).action == "queue"
    w.reset()
    assert w.offer(value=95, cost=0).action == "push"


def test_candidates_dedup_and_order():
    cands = generate_candidates(
        open_goals=[{"topic": "周报", "confidence": 0.9, "value": 80}],
        memory_gaps=[{"topic": "周报", "confidence": 0.7}, {"topic": "预算", "confidence": 0.75}],
        next_step_hint="周报",
    )
    assert [c.topic for c in cands] == ["周报", "预算"]
    assert cands[0].source == "active_goal"


def test_candidates_respect_min_confidence_and_cap():
    cands = generate_candidates(
        open_goals=[{"topic": f"g{i}", "confidence": 0.9} for i in range(5)],
        memory_gaps=[{"topic": "low", "confidence": 0.3}],
        max_candidates=3,
    )
    assert len(cands) == 3
    assert all(c.confidence >= 0.6 for c in cands)


def test_coverage_routing():
    assert plan_acquisition("x", 0.9, 1000).mode == "reuse"
    assert plan_acquisition("x", 0.5, 1000, ["gap"]).mode == "gap_search"
    assert plan_acquisition("x", 0.1, 1000, ["a", "b", "c", "d"]).queries == ["a", "b", "c"]
    assert plan_acquisition("x", 0.5, 0).mode == "insufficient_budget"


def test_artifact_requires_evidence():
    with pytest.raises(InsufficientEvidence):
        build_artifact("claim", [])
    assert build_artifact("claim", [Evidence("https://e.com")]).source_refs == ["https://e.com"]
