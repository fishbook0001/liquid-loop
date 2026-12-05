"""visual_evidence_sidecar 落地测试（MemEye 蒸馏候选 1）"""
from liquid_loop.visual_evidence import (
    annotate_evidence,
    collect_revalidations,
    evaluate_visual_candidate,
    infer_query_granularity,
    normalize_granularity,
    parse_visual_ref,
    route_candidates,
)


def _png(tmp_path):
    p = tmp_path / "shot.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\n")
    return p


def test_parse_visual_ref_requires_img_scheme(tmp_path):
    p = _png(tmp_path)
    assert parse_visual_ref(str(p))["available"] is False
    assert parse_visual_ref(str(p))["reason"] == "not_img_scheme"
    parsed = parse_visual_ref(f"img://{p}#region=10,20,30,40")
    assert parsed["available"] is True
    assert parsed["region"] == [10, 20, 30, 40]


def test_parse_visual_ref_missing_path_is_caption_only():
    parsed = parse_visual_ref("img:///no/such/file.png")
    assert parsed["available"] is False
    assert parsed["reason"] == "path_not_found"


def test_annotate_evidence_stale_and_current(tmp_path):
    p = _png(tmp_path)
    cur = annotate_evidence({
        "visual_ref": f"img://{p}", "visual_granularity": "X3",
        "timestamp": "2026-12-03T09:00:00+08:00",
    })
    assert cur["visual_mode"] == "instance"
    assert cur["visual_coverage"] == "raw"
    assert cur["visual_authority"] == "current"

    stale = annotate_evidence({
        "visual_ref": f"img://{p}", "visual_granularity": "X3",
        "superseded_by": "ev_new", "timestamp": "2026-12-03T09:00:00+08:00",
    })
    assert stale["visual_authority"] == "stale"


def test_high_granularity_without_raw_image_is_blocked():
    gate = evaluate_visual_candidate(
        {"content": "caption 里说桌上有一把钥匙", "timestamp": "2026-12-03T09:00:00+08:00"},
        requested_granularity="X4",
    )
    # 纯文本证据在 X2+ 查询下同样答不了细节，必须被 gate 拦下
    assert gate["allowed"] is False
    assert gate["reason"] == "caption_only_cannot_answer_granularity"
    assert gate["action"] == "revalidate"

    gate2 = evaluate_visual_candidate(
        {"visual_ref": "img:///no/such/file.png", "visual_granularity": "X1",
         "timestamp": "2026-12-03T09:00:00+08:00"},
        requested_granularity="X4",
    )
    assert gate2["allowed"] is False
    assert gate2["reason"] == "caption_only_cannot_answer_granularity"
    assert gate2["action"] == "revalidate"


def test_granularity_insufficient_region_for_instance(tmp_path):
    p = _png(tmp_path)
    gate = evaluate_visual_candidate({
        "visual_ref": f"img://{p}#region=0,0,100,100",
        "visual_granularity": "X2",
        "timestamp": "2026-12-03T09:00:00+08:00",
    }, requested_granularity="X3")
    assert gate["allowed"] is False
    assert gate["reason"] == "visual_granularity_insufficient"


def test_stale_visual_evidence_is_blocked(tmp_path):
    p = _png(tmp_path)
    gate = evaluate_visual_candidate({
        "visual_ref": f"img://{p}", "visual_granularity": "X4",
        "superseded_by": "ev_new", "timestamp": "2026-12-03T09:00:00+08:00",
    }, requested_granularity="X4")
    assert gate["allowed"] is False
    assert gate["reason"] == "stale_visual_evidence"
    assert gate["action"] == "revalidate"


def test_scene_level_caption_allowed_but_degraded():
    gate = evaluate_visual_candidate({
        "visual_ref": "img:///no/such/file.png", "visual_granularity": "X1",
        "timestamp": "2026-12-03T09:00:00+08:00",
    }, requested_granularity="X1")
    assert gate["allowed"] is True
    assert gate["degraded"] is True


def test_route_candidates_keeps_order_and_collects_revalidations(tmp_path):
    p = _png(tmp_path)
    cands = [
        {"id": "a", "content": "text only"},
        {"id": "b", "visual_ref": f"img://{p}", "visual_granularity": "X3",
         "timestamp": "2026-12-03T09:00:00+08:00"},
    ]
    routed = route_candidates(cands, query="截图里第几行是什么字")
    assert [c["id"] for c in routed] == ["a", "b"]
    assert routed[0]["visual_gate"]["allowed"] is False
    assert routed[0]["visual_gate"]["reason"] == "caption_only_cannot_answer_granularity"
    assert routed[1]["visual_gate"]["requested"] == "X4"
    # X3 实例图答不了 X4 像素题
    assert routed[1]["visual_gate"]["allowed"] is False
    assert len(collect_revalidations(routed)) == 2


def test_infer_query_granularity():
    assert infer_query_granularity("这张图是什么场景") == "X1"
    assert infer_query_granularity("画面左侧是什么") == "X2"
    assert infer_query_granularity("桌上那个图标是什么") == "X3"
    assert infer_query_granularity("截图里第几行写着密码") == "X4"
    # 无视觉语境的纯文本比较不应被误判成高粒度
    assert infer_query_granularity("哪个方案更好") == "X1"


def test_normalize_granularity():
    assert normalize_granularity("scene") == "X1"
    assert normalize_granularity("像素") == "X4"
    assert normalize_granularity("") == ""
