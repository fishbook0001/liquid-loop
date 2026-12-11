"""语义解指的边界测试。

这组测试锁住的不是「语义解指好不好」，而是「它不许偷偷生效」。

背景：用 bge-small 做整轮匹配（找「这句话在回应哪一轮」）在 1843 轮真实
语料上跑过，强解指率从 17.4% 涨到 37.5%，但逐条核对几乎全错——「那条结晶
打测试标签」解成「SOUL」，「那算了」解成「行调研1.00」。涨上来的全是噪声
被贴了 strong 标签。

所以这里只验证三条工程不变量，不验证效果：
  1. 不传 semantic 时不加载模型（老机器不该为一个未通过验证的路径付内存）
  2. 字面已经强解出来的指代，语义不许覆盖
  3. 「继续」类走 pending 分支，不进语义
"""

from __future__ import annotations

import pytest

from liquid_loop.intent.context import Context, resolve_semantic
from liquid_loop.intent.perception import feed, perceive_turn


class _Vec:
    """假的归一化向量：只支持点积，够算相似度就行。"""

    def __init__(self, x: float):
        self.x = x

    def __matmul__(self, other) -> float:
        return float(self.x * other.x)


class _FakeMatcher:
    """按关键词给分：带 probe 的文本得高分，其余按长度错开。

    用它而不是真模型，是因为这组测试要验的是控制流，不是语义质量。
    真模型跑一次要加载 92M 权重，在 CI 里没有意义。
    """

    def __init__(self, probe: str):
        self.probe = probe

    def embed(self, text: str) -> _Vec:
        if self.probe in text:
            return _Vec(1.0)
        return _Vec(0.1)


def test_semantic_is_off_by_default():
    ctx = Context()
    feed(ctx, "结晶机制上线了但没实测")
    r = perceive_turn("那条结晶呢", ctx)
    assert all(x["kind"] != "semantic" for x in r.resolved)


def test_semantic_only_fills_weak_anaphor():
    ctx = Context()
    feed(ctx, "结晶机制上线了但没实测")
    feed(ctx, "看了看别的东西")
    m = _FakeMatcher("结晶")
    r = perceive_turn("那条结晶呢", ctx, semantic=True, matcher=m)
    kinds = [x["kind"] for x in r.resolved]
    assert "semantic" in kinds


def test_semantic_does_not_override_strong_lexical():
    """vera 字面就能解对，语义不许把它换成别的东西。"""
    ctx = Context()
    feed(ctx, "控制 vera 却不能直接沟通")
    feed(ctx, "结晶机制上线了")
    m = _FakeMatcher("结晶")
    r = perceive_turn("那vera呢", ctx, semantic=True, matcher=m)
    targets = [x["target"] for x in r.resolved]
    assert "vera" in targets
    assert all(x["kind"] != "semantic" for x in r.resolved)


def test_continue_never_goes_semantic():
    """「继续」要的是未完成事项，不是语义最像的那一轮。"""
    ctx = Context()
    feed(ctx, "先看模型")
    ctx.turns[-1].done = False
    m = _FakeMatcher("模型")
    r = perceive_turn("继续", ctx, semantic=True, matcher=m)
    assert all(x["kind"] != "semantic" for x in r.resolved)


def test_empty_context_returns_empty_at_any_score():
    ctx = Context()
    out, score, margin = resolve_semantic(ctx, ("这个",), "这个怎么弄")
    assert out == ()
    assert score == 0.0
    assert margin == 0.0


def test_non_identifier_target_stays_weak():
    """从历史轮取出的纯中文片段仍然是 weak——相似度高不等于它是名词。"""
    ctx = Context()
    feed(ctx, "结晶机制上线了")
    m = _FakeMatcher("结晶")
    r = perceive_turn("那条结晶呢", ctx, semantic=True, matcher=m)
    sem = [x for x in r.resolved if x["kind"] == "semantic"]
    assert sem
    assert all(x["weak"] for x in sem)