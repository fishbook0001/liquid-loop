"""意图词表回归：集合类型、代表标记在位、功能字不误伤实义词。"""

from __future__ import annotations

from liquid_loop.intent import lexicon


def test_lexicons_are_nonempty_frozensets():
    for name in ("NORM", "INCREMENT", "DEIXIS", "QUESTION", "FUNC"):
        words = getattr(lexicon, name)
        assert isinstance(words, frozenset)
        assert words


def test_expected_markers_present():
    assert "必须" in lexicon.NORM
    assert "另外" in lexicon.INCREMENT
    assert "这个" in lexicon.DEIXIS
    assert "吗" in lexicon.QUESTION
    assert "的" in lexicon.FUNC


def test_func_excludes_content_words():
    assert "规则" not in lexicon.FUNC
    assert "扫描" not in lexicon.FUNC
