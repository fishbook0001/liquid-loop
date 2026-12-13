"""确定性两轮证据扩展测试（SAG2 可借鉴子集，2026-12-13）。

边界：只保留种子证据、有界桥接词、已见去重；不接远程评分模型、神经重排或编译扩展。
"""
from liquid_loop.multihop_expansion import expand_multihop_evidence
from liquid_loop.recall_filter import hybrid_recall_pipeline


def _seed_and_neighbor():
    return [
        {
            "id": "seed-1",
            "content": "Apple Neural Engine runs liquid neural networks",
            "score": 0.8,
        },
        {
            "id": "neighbor-1",
            "content": "Liquid AI LFM2 optimizes Neural Engine inference",
            "score": 0.0,
        },
        {
            "id": "unrelated-1",
            "content": "Banana grape watermelon summer fruit",
            "score": 0.0,
        },
    ]


def test_seed_evidence_preserved_and_seen_ids_deduplicated():
    candidates = _seed_and_neighbor()
    out, report = expand_multihop_evidence(
        "Apple Neural Engine", candidates[:1], corpus=candidates, seed_k=2, term_limit=5
    )
    ids = [item["id"] for item in out]
    assert ids[0] == "seed-1"
    assert report["seen_count"] == 1
    assert report["hops"] == 1
    assert all(item["multihop_seed"] for item in out if item["id"] == "seed-1")


def test_bounded_bridge_terms_recall_unseen_neighbor():
    candidates = _seed_and_neighbor()
    out, report = expand_multihop_evidence(
        "Apple Neural Engine", candidates[:1], corpus=candidates,
        seed_k=2, term_limit=3, candidate_k=5,
    )
    ids = [item["id"] for item in out]
    assert "neighbor-1" in ids
    neighbor = next(item for item in out if item["id"] == "neighbor-1")
    assert neighbor["multihop_expanded"] is True
    assert report["expanded_count"] == 1
    assert len(report["expansion_terms"]) <= 3


def test_unrelated_candidate_is_not_expanded():
    candidates = _seed_and_neighbor()
    out, _ = expand_multihop_evidence(
        "Apple Neural Engine", candidates[:1], corpus=candidates,
        seed_k=2, term_limit=5, candidate_k=5,
    )
    ids = [item["id"] for item in out]
    assert "unrelated-1" not in ids


def test_chinese_bigram_bridge_recalls_neighbor_without_unrelated():
    candidates = [
        {"id": "seed-cn", "content": "液环记忆保留用户偏好与历史结论", "score": 0.7},
        {"id": "neighbor-cn", "content": "偏好检索需要历史结论作为前提", "score": 0.0},
        {"id": "unrelated-cn", "content": "山地自行车头盔轮胎骑行装备", "score": 0.0},
    ]
    out, _ = expand_multihop_evidence(
        "液环记忆 偏好", candidates[:1], corpus=candidates,
        seed_k=2, term_limit=10, candidate_k=5,
    )
    ids = [item["id"] for item in out]
    assert "neighbor-cn" in ids
    assert "unrelated-cn" not in ids


def test_hybrid_pipeline_exposes_expansion_call_site():
    candidates = _seed_and_neighbor()
    out, report = hybrid_recall_pipeline(
        "Apple Neural Engine", candidates, k=5
    )
    ids = [item["id"] for item in out]
    assert "neighbor-1" in ids
    assert report["mode"] == "hybrid"
    assert report["multihop_expanded_count"] == 1
