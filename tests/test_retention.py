# -*- coding: utf-8 -*-
"""retention 最小单测：边界、地板、日上限、日切、核心不衰减。"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from liquid_loop.retention import (  # noqa: E402
    MemoryItem, apply_tick, declare_importance, recall, shadow_report, tier_of,
)

T = datetime(2026, 12, 2, 9, 0)


def test_band_boundaries():
    assert tier_of(0.88) == ("core", 10)
    assert tier_of(0.879) == ("important", 1)
    assert tier_of(0.72) == ("important", 10)
    assert tier_of(0.719) == ("normal", 1)
    assert tier_of(0.0) == ("edge", 10)


def test_floor_raises_tier_and_level():
    it = MemoryItem(id="m1", strength=0.10)
    assert it.tier == "edge"
    r = declare_importance(it, "这件事很重要", floor_tier="core")
    assert r["after"] == ("core", 1)
    assert it.level == 1


def test_floor_requires_quote():
    it = MemoryItem(id="m2")
    try:
        declare_importance(it, "  ")
    except ValueError:
        pass
    else:
        raise AssertionError("空 quote 应拒绝")


def test_recall_caps_two_levels_per_day():
    it = MemoryItem(id="m3", strength=0.30, last_recall_at=T)
    levels = []
    for _ in range(4):
        recall(it, T)
        levels.append(it.level)
    assert levels[0] == 3 and levels[1] == 2
    assert levels[2] == levels[3] == 2  # 当日第 3、4 次不再升


def test_recall_does_not_cross_tier():
    it = MemoryItem(id="m4", strength=0.599)  # minor 层 1 级
    before = it.tier
    recall(it, T)
    assert it.tier == before and it.level == 1


def test_tick_waits_five_days():
    it = MemoryItem(id="m5", strength=0.55, last_recall_at=T)  # minor level 5
    r = apply_tick(it, T + timedelta(days=4))
    assert not r["changed"] and it.strength == 0.55


def test_tick_one_step_drop():
    import random
    it = MemoryItem(id="m6", strength=0.55, last_recall_at=T)
    lv = it.level
    apply_tick(it, T + timedelta(days=6), rng=random.Random(1))  # 0.134 < 0.30
    assert it.level == lv + 1


def test_floor_blocks_decay():
    it = MemoryItem(id="m7", strength=0.10, last_recall_at=T)
    declare_importance(it, "记住这个", floor_tier="normal")
    import random
    r = apply_tick(it, T + timedelta(days=30), rng=random.Random(1))
    assert it.tier == "normal" and it.level >= 1


def test_core_never_decays():
    import random
    it = MemoryItem(id="m8", strength=0.95, last_recall_at=T)
    r = apply_tick(it, T + timedelta(days=60), rng=random.Random(1))
    assert not r["changed"] and it.tier == "core"


def test_shadow_does_not_mutate():
    it = MemoryItem(id="m9", strength=0.55, last_recall_at=T)
    shadow_report([it], T + timedelta(days=6))
    assert it.strength == 0.55


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("ALL PASS")
