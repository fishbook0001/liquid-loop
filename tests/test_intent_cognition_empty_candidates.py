"""认知层 bind 空候选分支回归：安全返回、确定性、签名契约。"""

from __future__ import annotations

import inspect

from liquid_loop.intent import cognition, perception


def test_cognition_bind_empty_candidates_is_safe_and_deterministic():
    sig = perception.perceive("")
    params = inspect.signature(cognition.bind).parameters
    assert len(params) >= 2

    out1 = cognition.bind(sig, [])
    out2 = cognition.bind(perception.perceive(""), [])

    assert out1 == out2 == []
