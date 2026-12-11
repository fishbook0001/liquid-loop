"""上下文层与带上下文感知的回归。

这一层的判据只有一条：指代能不能解到具体对象，且解出来的东西可追溯。
解不出来要老实返回空，不能编一个——编出来的指代比没解指更危险，
因为它会让后面的绑定看起来有依据。
"""

from __future__ import annotations

from liquid_loop.intent.context import Context, Turn, entities_of
from liquid_loop.intent.perception import feed, perceive, perceive_turn


def test_empty_context_resolves_to_nothing():
    ctx = Context()
    r = perceive_turn("继续", ctx)
    assert r.deixis  # 词表认得「继续」
    assert r.resolved == ()  # 但没有可承接的对象，不编


def test_continue_prefers_pending_over_turn():
    """pending 有状态背书，优先级高于「上一轮看起来没做完」。"""
    ctx = Context()
    feed(ctx, "把 8790 重启", done=False)
    ctx.pending.append("确认健康检查 200")
    r = perceive_turn("继续", ctx)
    assert r.resolved[0]["kind"] == "pending"
    assert r.resolved[0]["target"] == "确认健康检查 200"


def test_continue_falls_back_to_unfinished_turn():
    ctx = Context()
    feed(ctx, "把 8790 重启", done=False)
    r = perceive_turn("继续", ctx)
    assert r.resolved[0]["kind"] == "turn"
    assert "8790" in r.resolved[0]["target"]


def test_same_refers_to_previous_act():
    ctx = Context()
    feed(ctx, "把 8790 重启", act="write")
    r = perceive_turn("同上", ctx)
    top = r.resolved[0]
    assert (top["marker"], top["kind"], top["target"]) == ("同上", "act", "write")
    assert top["weak"] is False


def test_anaphor_refers_to_last_entity():
    ctx = Context()
    feed(ctx, "把 8790 记忆服务重启")
    r = perceive_turn("那个呢", ctx)
    assert r.resolved[0]["kind"] == "entity"
    assert r.resolved[0]["target"] == "记忆服务重启"


def test_nested_marker_does_not_double_resolve():
    """「那个」里的「那」也命中词表，但只能算一次指代。"""
    ctx = Context()
    feed(ctx, "把 8790 记忆服务重启")
    r = perceive_turn("那个呢", ctx)
    assert len(r.resolved) == 1
    assert r.resolved[0]["marker"] == "那个"


def test_entity_keeps_hyphenated_identifier():
    """bge-small-zh 是一个标识，不该被连字符切成三段。"""
    ents = entities_of("把 bge-small-zh 换成 Qwen3.5-4B")
    assert "bge-small-zh" in ents
    assert "Qwen3.5-4B" in ents


def test_entity_drops_deixis_words():
    ents = entities_of("那个先别动")
    assert "那个" not in ents


def test_perceive_turn_without_context_matches_perceive():
    a, b = perceive("必须在本机跑"), perceive_turn("必须在本机跑")
    for f in ("text", "norms", "numbers", "is_imperative"):
        assert getattr(a, f) == getattr(b, f)


def test_window_keeps_only_recent_turns():
    ctx = Context(limit=3)
    for i in range(6):
        ctx.add(Turn(role="user", text=f"第{i}轮"))
    assert len(ctx.turns) == 3
    assert ctx.turns[-1].text == "第5轮"


def test_target_dedupes_across_markers():
    """两个不同标记指到同一对象，证据只留一条。"""
    ctx = Context()
    feed(ctx, "把 8790 记忆服务重启")
    ctx.turns[-1].entities = ("记忆服务",)
    res = ctx.resolve_all({"那个", "这个"})
    assert len([r for r in res if r["kind"] == "entity"]) == 1

def test_anaphor_prefers_identifier_in_same_sentence():
    """「那 vera 呢」里 vera 就在本句，不需要回历史。"""
    ctx = Context()
    feed(ctx, "控制 vera 却不能直接沟通")
    r = perceive_turn("那vera呢", ctx)
    assert r.resolved[0]["kind"] == "self_id"
    assert r.resolved[0]["target"] == "vera"
    assert r.resolved[0]["weak"] is False


def test_anaphor_picks_nearest_not_last():
    """「那 omp 呢也装回来」最近的是 omp，不是后面的「装回来」。"""
    r = perceive_turn("那omp呢也装回来", Context())
    assert r.resolved[0]["target"] == "omp"


def test_chinese_phrase_is_marked_weak():
    """纯中文片段当实体时标 weak——回放证实这类多半是谓词短语。"""
    ctx = Context()
    feed(ctx, "这条结晶打测试标签")
    r = perceive_turn("那条结晶打测试标签", ctx)
    assert r.resolved[0]["weak"] is True
    assert r.resolved[0]["kind"] == "self_zh"


def test_continue_without_pending_falls_back_to_recent_weak():
    """没有任务状态时「继续」只能给最近一条指令，并且必须标 weak。"""
    ctx = Context()
    feed(ctx, "深度打扫战场")
    feed(ctx, "继续")  # 紧邻的这条本身也是「继续」，不该被当成目标
    r = perceive_turn("继续", ctx)
    assert r.resolved[0]["kind"] == "recent"
    assert r.resolved[0]["target"] == "深度打扫战场"
    assert r.resolved[0]["weak"] is True
