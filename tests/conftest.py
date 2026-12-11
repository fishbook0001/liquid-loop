"""测试全局隔离。

不这样做的后果是实测过的：意图引擎转成默认常驻后，跑一遍全量测试会往
`liquidloop-state/intent_shadow.jsonl` 写进 490 行日志，全部是测试用例内容
（238 条 `fact-N` + 252 条「液环一致性走…」这类断言文本）。真实记忆库没被污染
——测试用 tempdir 建 state——但生产观察日志被灌满了，看统计时分不清哪些是
真实写入。

所以这里把 shadow 日志指到会话级临时目录。单个测试若自己 monkeypatch
LIQUID_INTENT_SHADOW_LOG，优先级更高，不受影响。
"""

from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True, scope="session")
def _isolate_intent_shadow(tmp_path_factory):
    d = tmp_path_factory.mktemp("intent_shadow")
    os.environ["LIQUID_INTENT_SHADOW_LOG"] = str(d / "shadow.jsonl")
    yield
    os.environ.pop("LIQUID_INTENT_SHADOW_LOG", None)