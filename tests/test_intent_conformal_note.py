"""保形决策记录：动作与可交换性前提声明一起返回（纯 Python，不依赖 numpy）。"""

from __future__ import annotations

from liquid_loop.intent.conformal import coverage_note, decide_with_note


def test_decide_with_note_carries_premise():
    out = decide_with_note(("a",))
    assert out["action"] == "act"
    assert out["note"] == coverage_note()


def test_decide_with_note_empty_set_asks():
    out = decide_with_note(())
    assert out["action"] == "ask"
    assert out["note"]
