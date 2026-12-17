"""分析层降级守卫：判定器异常时退化为 insufficient，不向调用方抛错、不产出覆写帧。"""

from __future__ import annotations

from liquid_loop.intent import analysis
from liquid_loop.intent.cognition import Candidate


def test_analyze_matcher_typeerror_degrades_without_supersede(monkeypatch):
    def boom(*args, **kwargs):
        raise TypeError("bad olds")

    matcher = analysis._default_matcher()
    monkeypatch.setattr(matcher, "judge3", boom)

    frame = analysis.analyze(
        "清理磁盘前先跑存活扫描的规则必须先执行",
        [Candidate("c1", "旧规则内容足够长用于骨架比对")],
    )
    assert frame.act != analysis.Act.SUPERSEDE
    assert any("semantic_unavailable" in reason for reason in frame.reason)
