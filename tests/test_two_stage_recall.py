"""两段式召回的最小契约测试（PMM 落点）。

只测不变量，不测效果:
  1. 定位不超预算
  2. 定位不丢 id（可回取）
  3. 同预算下定位可见数 > 全文可见数
  4. 取回是全文，未知 id 不伪造
  5. 未开两段式时旧路径一字不变
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from liquid_loop.recall_pipeline import RecallPipeline            # noqa: E402
from liquid_loop.two_stage_recall import (                        # noqa: E402
    LOCATOR_GIST_CHARS, TwoStageRecall,
)


def _anchors(n=20, body=800):
    return [
        {"id": f"m{i:02d}", "name": f"条目{i}", "description": f"条目{i} " + "内容" * (body // 2)}
        for i in range(n)
    ]


def test_gist_is_short():
    a = _anchors(1)[0]
    ts = TwoStageRecall([a], budget=500)
    loc = ts.locate("条目0")
    assert loc.visible == 1
    assert len(loc.locators[0].gist) <= LOCATOR_GIST_CHARS


def test_budget_is_respected():
    ts = TwoStageRecall(_anchors(20), budget=60)
    loc = ts.locate("条目")
    assert loc.used_tokens <= 60
    assert loc.budget == 60


def test_locators_keep_ids_and_order():
    ts = TwoStageRecall(_anchors(20), budget=10_000, locate_k=20)
    loc = ts.locate("条目")
    ids = [l.id for l in loc.locators]
    assert ids and all(i.startswith("m") for i in ids)
    assert [l.score for l in loc.locators] == sorted(
        [l.score for l in loc.locators], reverse=True)
    assert len(set(ids)) == len(ids)


def test_fetch_returns_full_text_and_no_fabrication():
    ts = TwoStageRecall(_anchors(20), budget=10_000, locate_k=20)
    loc = ts.locate("条目")
    first = loc.locators[0].id
    got = ts.fetch([first, "no-such-id"])
    assert first in got and len(got[first]) > len(loc.locators[0].gist)
    assert "no-such-id" not in got


def test_same_budget_more_visible_than_full_text():
    anchors = _anchors(20)
    ts = TwoStageRecall(anchors, budget=200, locate_k=20)
    loc = ts.locate("条目")
    pipe = RecallPipeline(anchors, strategy="hybrid", budget=200, top_k=20,
                          two_stage=False, enable_rerank=False, enable_safety=False)
    full = pipe("条目")
    assert loc.visible > len(full.stage2_included)


def test_pipeline_two_stage_wires_through():
    anchors = _anchors(10)
    p = RecallPipeline(anchors, strategy="hybrid", budget=500,
                       two_stage=True, locate_k=10, enable_safety=False)
    r = p("条目")
    assert r.locators and isinstance(r.final_output, str)
    assert r.locate_used_tokens <= 500
    ids = [x["id"] for x in r.locators]
    assert p.fetch(ids[:1])


def test_pipeline_default_path_unchanged():
    anchors = _anchors(10)
    p = RecallPipeline(anchors, strategy="hybrid", budget=500,
                       enable_safety=False, enable_rerank=False)
    r = p("条目")
    assert r.locators == []
    assert isinstance(r.final_output, list)
    assert p.fetch(["m00"]) == {}
