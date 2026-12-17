"""追加判定：子句在抹掉句读/空白后仍应完整留在新内容里才算追加。"""

from __future__ import annotations

from liquid_loop.intent.gate import is_append


def test_is_append_ignores_punctuation_spacing():
    old = "规则A必须先跑存活扫描，失败即告警"
    new = "规则A必须先跑存活扫描，失败即告警，另外追加磁盘清理"
    assert is_append(old, new)


def test_is_append_false_when_clause_reworded():
    old = "规则A必须先跑存活扫描"
    new = "规则B改为定期巡检磁盘空间"
    assert not is_append(old, new)
