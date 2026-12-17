"""认知层绑定回归：候选排序、证据记录、margin 分差口径。"""

from __future__ import annotations

from liquid_loop.intent import cognition, perception


def _sig():
    return perception.perceive("清理磁盘前先跑存活扫描 threshold 0.25")


def test_bind_empty_candidates_returns_empty():
    assert cognition.bind(_sig(), []) == []


def test_bind_sorts_by_score_desc():
    cands = [
        cognition.Candidate("c2", "咖啡简餐与文创货架运营"),
        cognition.Candidate("c1", "清理磁盘前先跑存活扫描 threshold 0.25"),
    ]
    bindings = cognition.bind(_sig(), cands)
    assert [b.candidate_id for b in bindings] == ["c1", "c2"]
    assert bindings[0].score >= bindings[1].score


def test_bind_records_shared_evidence():
    cands = [cognition.Candidate("c1", "清理磁盘前先跑存活扫描 threshold 0.25")]
    binding = cognition.bind(_sig(), cands)[0]
    assert binding.evidence
    assert any(e.startswith("strong:") for e in binding.evidence)


def test_margin_empty_is_zero():
    assert cognition.margin([]) == 0.0


def test_margin_single_binding_is_its_score():
    cands = [cognition.Candidate("c1", "清理磁盘前先跑存活扫描 threshold 0.25")]
    bindings = cognition.bind(_sig(), cands)
    assert cognition.margin(bindings) == bindings[0].score


def test_binding_as_dict_shape():
    cands = [cognition.Candidate("c1", "清理磁盘前先跑存活扫描 threshold 0.25")]
    detail = cognition.bind(_sig(), cands)[0].as_dict()
    assert set(detail) == {"id", "score", "strong", "norms", "content", "evidence"}
