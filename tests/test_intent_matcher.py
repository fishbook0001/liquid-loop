"""字面结构判定器回归：Dice 相似度、取值槽骨架、三态判定守卫。"""

from __future__ import annotations

import pytest

from liquid_loop.intent import matcher
from liquid_loop.intent.semantic import DEC_DISJOINT, DEC_INSUFFICIENT, DEC_SUPERSEDE


def test_similarity_identical_is_one():
    assert matcher.similarity("规则一", "规则一") == 1.0


def test_similarity_empty_side_is_zero():
    assert matcher.similarity("", "规则") == 0.0
    assert matcher.similarity("规则", "") == 0.0


def test_similarity_is_symmetric():
    assert matcher.similarity("磁盘清理", "存活扫描") == matcher.similarity("存活扫描", "磁盘清理")


def test_skeleton_masks_value_slots():
    assert matcher.skeleton("日志级别是 info") == matcher.skeleton("日志级别是 warn")
    assert "<V>" in matcher.skeleton("阈值 0.25")


def test_skeleton_similarity_beats_raw_on_value_only_change():
    a, b = "默认日志级别是 info", "默认日志级别是 warn"
    assert matcher.skeleton_similarity(a, b) > matcher.similarity(a, b)


def test_judge3_exact_match_supersedes():
    m = matcher.StructuralMatcher()
    dec, score, pick = m.judge3("清理磁盘前先跑存活扫描", ["清理磁盘前先跑存活扫描"])
    assert dec == DEC_SUPERSEDE
    assert score == 1.0
    assert pick is not None


def test_judge3_empty_candidates_disjoint():
    dec, score, pick = matcher.StructuralMatcher().judge3("某条规则", [])
    assert dec == DEC_DISJOINT
    assert score == 0.0
    assert pick is None


def test_judge3_empty_body_insufficient():
    dec, score, _ = matcher.StructuralMatcher().judge3("   ", ["旧规则"])
    assert dec == DEC_INSUFFICIENT
    assert score == 0.0


def test_judge3_string_old_raises_type_error():
    with pytest.raises(TypeError):
        matcher.StructuralMatcher().judge3("x", "旧规则")


def test_judge_bool_matches_supersede():
    m = matcher.StructuralMatcher()
    ok, score, pick = m.judge("清理磁盘前先跑存活扫描", ["清理磁盘前先跑存活扫描"])
    assert ok is True
    assert score == 1.0
    assert pick is not None


def test_build_matcher_returns_structural():
    assert isinstance(matcher.build_matcher("anything"), matcher.StructuralMatcher)
