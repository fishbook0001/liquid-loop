"""感知层单字词边界：规范词/增量词的单字标记不得作为更长中文词的子串误命中。"""

from __future__ import annotations

from liquid_loop.intent.perception import perceive


def test_single_char_norm_not_substring_inside_word():
    sig = perceive("反应速度需要加快")
    assert "应" not in sig.norms
    assert "需要" in sig.norms


def test_single_char_increment_not_substring_inside_word():
    sig = perceive("刚才那条记录")
    assert "才" not in sig.norms


def test_single_char_norm_stands_alone_still_hits():
    sig = perceive("需")
    assert "需" in sig.norms


def test_deixis_keeps_substring_match():
    sig = perceive("那条结晶打测试标签")
    assert "那" in sig.deixis
