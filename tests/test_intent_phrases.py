"""共享承接短语词表回归：集合类型、代表成员、互斥口径、并集关系。"""

from __future__ import annotations

from liquid_loop.intent import phrases


def test_phrase_sets_are_nonempty_frozensets():
    for name in ("CONTINUE", "SAME", "CONFIRM", "EXPAND", "ANAPHOR", "CONTINUE_OR_SAME"):
        words = getattr(phrases, name)
        assert isinstance(words, frozenset)
        assert words


def test_core_members_present():
    assert "继续" in phrases.CONTINUE
    assert "同上" in phrases.SAME
    assert "确认" in phrases.CONFIRM
    assert "补充" in phrases.EXPAND
    assert "这个" in phrases.ANAPHOR


def test_continue_confirm_expand_are_disjoint():
    assert not (phrases.CONTINUE & phrases.CONFIRM)
    assert not (phrases.CONTINUE & phrases.EXPAND)
    assert not (phrases.CONFIRM & phrases.EXPAND)


def test_continue_or_same_is_union():
    assert phrases.CONTINUE_OR_SAME == phrases.CONTINUE | phrases.SAME
