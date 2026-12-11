"""同义归一的回归测试。

只测纯函数，不加载模型——外挂盘上的 bge 不是每个环境都有，测试不能依赖它。
真正需要模型的语义判定，指标记在 experiments/intent_engine/bench.py 的输出里。
"""

from __future__ import annotations

from liquid_loop.intent.normalize import normalize


def test_single_pass_no_cascade():
    """「预发布环境」不能先变「预发布」再被「预发」二次命中成「预发布布」。"""
    assert normalize("预发布环境") == "预发布"
    assert normalize("预发布") == "预发布"


def test_idempotent():
    s = "发布前必须先在 staging 跑一遍完整用例，全部通过才允许打 tag"
    once = normalize(s)
    assert normalize(once) == once


def test_c16_both_sides_converge():
    a = "发布前必须先在 staging 跑一遍完整用例，全部通过才允许打 tag"
    b = "上线流程：先在预发布环境跑全量测试，通过后才允许标记版本"
    na, nb = normalize(a), normalize(b)
    for token in ("发布", "预发布", "测试", "标记版本"):
        assert token in na, f"{token} 未收敛: {na}"
        assert token in nb, f"{token} 未收敛: {nb}"


def test_does_not_touch_unrelated():
    """「报告 / 文书」不等价，故意不入表，不能被改写。"""
    s = "所有报告只用 Markdown 格式，结论写在最前面"
    assert normalize(s) == s


def test_english_case_insensitive():
    assert "发布" in normalize("Release 前要跑测试")
    assert normalize("RELEASE") == "发布"