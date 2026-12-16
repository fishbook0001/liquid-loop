"""意图锚点高频词、因果耦合与单句匹配分析的确定性回归。"""
from __future__ import annotations

from liquid_loop.intent.anchor_analysis import (
    analyze_corpus,
    match_row,
    tokenize_text,
)


POLICY = {
    "continue": {"capability": "general-execute", "auth_level": "local-write", "delegate_ok": True, "route_mode": "action"},
    "expand": {"capability": "general-execute", "auth_level": "local-write", "delegate_ok": True, "route_mode": "action"},
    "source": {"capability": "research-ingest", "auth_level": "read", "delegate_ok": True, "route_mode": "evidence"},
    "execute": {"capability": "general-execute", "auth_level": "local-write", "delegate_ok": True, "route_mode": "action"},
}


ROWS = [
    {"text": "继续执行调度器回归", "label": "continue", "scenario": "推进未完任务", "context_required": True},
    {"text": "继续补充代码审计规则", "label": "expand", "scenario": "追加既有方案", "context_required": True},
    {"text": "调研 ACON 论文和 GitHub 仓库", "label": "source", "scenario": "外部素材投料", "context_required": False},
    {"text": "代码调试与审计脚本", "label": "execute", "scenario": "本地动作执行", "context_required": False},
]


def test_tokenize_strips_url_noise_and_keeps_discriminative_tokens() -> None:
    tokens = set(tokenize_text("调研 ACON 论文 https://v.douyin.com/abc/ 12345"))

    assert "acon" in tokens
    assert "论文" in tokens
    assert "12345" in tokens
    assert not any("douyin" in token or "http" in token for token in tokens)


def test_analyze_corpus_builds_label_anchors_lift_evidence_and_policy_chain() -> None:
    result = analyze_corpus(ROWS, POLICY)

    assert result["row_count"] == 4
    assert result["label_counts"] == {"continue": 1, "expand": 1, "source": 1, "execute": 1}
    assert set(result["anchors"]) == set(POLICY)
    source_anchors = {item["token"]: item for item in result["anchors"]["source"]}
    assert "acon" in source_anchors
    assert source_anchors["acon"]["row_count"] == 1
    assert source_anchors["acon"]["lift"] >= 1.0
    assert source_anchors["acon"]["evidence"] == ["调研 ACON 论文和 GitHub 仓库"]

    match = next(item for item in result["matches"] if item["truth_label"] == "source")
    assert match["policy"] == POLICY["source"]
    assert match["scenario"] == "外部素材投料"
    chain_stages = [item["stage"] for item in match["causal_chain"]]
    assert chain_stages == ["input", "perception", "anchor", "classification", "policy"]


def test_match_row_reports_prediction_nearest_exemplar_and_context_coupling() -> None:
    row = ROWS[0]
    match = match_row(row, POLICY)

    assert match["truth_label"] == "continue"
    assert "predicted_label" in match
    assert match["nearest_label"] in POLICY
    assert match["nearest_exemplar"]
    assert match["policy"] == POLICY["continue"]
    assert any("pending" in note or "上下文" in note for note in match["coupling_notes"])


def test_coupling_edges_mark_shared_labels_and_context_dependency() -> None:
    result = analyze_corpus(ROWS, POLICY)
    context_labels = {item["label"] for item in result["coupling"]["context_dependent"]}

    assert {"continue", "expand"} <= context_labels
    assert all(edge["label_a"] != edge["label_b"] for edge in result["coupling"]["label_pairs"])
