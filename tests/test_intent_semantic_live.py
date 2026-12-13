"""语义判据的实战防线：出处块剥离、模板剥离、空正文保守。

这三个函数不是锦上添花，是实战测出来的。第一版直接上真实库，903 对里 260 对
被判重（28.79%），全部因为模型在比 `[蒸馏 junshi_xxx · 源军师调研 …]` 前缀。
"""

import pytest

from liquid_loop.intent.semantic import (
    SemanticMatcher,
    _prep,
    semantic_available,
    strip_boilerplate,
    strip_evidence_header,
)

RULE_BODY = "上线流程：先在预发布环境跑全量测试，通过后才允许标记版本。"


@pytest.fixture
def matcher_guard():
    available, reason = semantic_available()
    if not available:
        pytest.skip(reason)


def test_strip_short_header():
    t = "[蒸馏 q_20261210_d928_context7] " + RULE_BODY
    assert strip_evidence_header(t) == RULE_BODY


def test_strip_long_header_with_url():
    """前缀带 URL 时会超过 200 字，上限不够就整块漏剥——实测贡献 8 对跨 anchor 误判。"""
    url = "https://huggingface.co/" + "x" * 260
    t = f"[蒸馏 junshi_xiaobai_20261209_01_candidate01 · 源军师调研 · HuggingFace {url}] " + RULE_BODY
    assert strip_evidence_header(t) == RULE_BODY


def test_keep_bracket_without_source_hint():
    """正文里的方括号引用不是出处块，不能剥。"""
    t = "[1] 这条规则要求所有提交前必须跑完整测试套件再合并分支。"
    assert strip_evidence_header(t) == t


def test_header_only_returns_empty():
    """剥完只剩「。主线域：vera。」这类，返回空串，由调用方按不覆写处理。"""
    t = "[蒸馏 q_20261210_1336_流程管控制表七维度 · 源军师速记(quick)] 。主线域：vera。"
    assert strip_evidence_header(t) == ""


def test_strip_boilerplate():
    t = "> 生效：2026-08-20（飞哥指令）\n> 来源：某报告\n核心规则：写入前先校验。"
    out = strip_boilerplate(t)
    assert "生效：" not in out and "来源：" not in out
    assert "核心规则：写入前先校验。" in out


def test_strip_fixed_sentence():
    t = "规则甲。本地无可 import 模块，无任务集 AB 实测。"
    assert "无任务集 AB" not in strip_boilerplate(t)


def test_prep_combines():
    t = "[MemEvo规则·R23] > 生效：2026-08-20\n" + RULE_BODY
    out = _prep(t)
    assert "MemEvo" not in out and "生效" not in out
    assert RULE_BODY in out


def test_judge_empty_new_not_supersede(matcher_guard):
    """正文无效时宁可 append。覆写不可逆，漏判只多留一条。"""
    m = SemanticMatcher()
    got, score, target = m.judge("[蒸馏 q_x · 源军师调研]", [RULE_BODY])
    assert got is False and score == 0.0 and target is None


def test_judge_skips_empty_old(matcher_guard):
    m = SemanticMatcher()
    got, score, target = m.judge(RULE_BODY, ["[蒸馏 q_x · 源军师调研]"])
    assert got is False


def test_judge_same_rule_across_header(matcher_guard):
    """同一规则换了出处前缀，仍应判同一条。"""
    m = SemanticMatcher()
    new = "[蒸馏 junshi_20261211_02 · 源军师调研] " + RULE_BODY
    old = "[MemEvo规则·R30] " + RULE_BODY
    got, score, _ = m.judge(new, [old])
    assert got is True and score >= 0.99