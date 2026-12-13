"""影子观察层：只记建议不执行，任何异常都不能阻塞真实写入。"""

import json

import pytest

from liquid_loop import WorkspaceState
from liquid_loop.intent import shadow
from liquid_loop.intent.semantic import semantic_available

OLD = "上线流程：先在预发布环境跑全量测试，通过后才允许标记版本"
NEW = "发布前必须先在 staging 跑一遍完整用例，全部通过才允许打 tag"


@pytest.fixture
def log(tmp_path, monkeypatch):
    p = tmp_path / "shadow.jsonl"
    monkeypatch.setenv("LIQUID_INTENT_SHADOW", "1")
    monkeypatch.setenv("LIQUID_INTENT_SHADOW_LOG", str(p))
    return p


@pytest.fixture
def matcher_guard():
    available, reason = semantic_available()
    if not available:
        pytest.skip(reason)


def test_disabled_writes_nothing(tmp_path, monkeypatch):
    p = tmp_path / "off.jsonl"
    # 默认是开启的（见 shadow.enabled），要关必须显式设 0
    monkeypatch.setenv("LIQUID_INTENT_SHADOW", "0")
    monkeypatch.setenv("LIQUID_INTENT_SHADOW_LOG", str(p))
    assert shadow.observe("a", NEW, [("e1", OLD)]) is None
    assert not p.exists()


def test_observe_supersede(log, matcher_guard):
    rec = shadow.observe("a", NEW, [("e1", OLD)])
    assert rec["act"] == "supersede" and rec["score"] >= 0.9 and rec["target"] == "e1"
    assert len(log.read_text(encoding="utf-8").strip().splitlines()) == 1


def test_observe_no_olds(log):
    assert shadow.observe("a", NEW, []) is None
    assert not log.exists()


def test_observe_swallows_error(log, monkeypatch):
    """模型不可用时也不能抛，真实写入必须照常进行。"""
    import liquid_loop.intent.gate as gt

    def boom(*a, **k):
        raise RuntimeError("model down")

    # 默认走 gate，所以要打穿 gate 这条路径
    monkeypatch.setattr(gt, "gate", boom)
    assert shadow.observe("a", NEW, [("e1", OLD)]) is None


def test_stats(log, matcher_guard):
    shadow.observe("a", NEW, [("e1", OLD)])
    shadow.observe("a", "邮件签名统一加职务行", [("e1", OLD)])
    s = shadow.stats(str(log))
    assert s["records"] == 2 and s["supersede"] == 1
    assert sum(s["acts"].values()) == 2


def test_scoped_to_same_anchor(log, matcher_guard):
    """跨 anchor 不参与判定：平行知识不是同一条规则的新版本。

    同一句在 a1 里跟它的旧规则判 supersede，在 a2 里看不见 a1 的规则就不判。
    """
    ws = WorkspaceState()
    a1 = ws.add_anchor("probe_a1")
    a2 = ws.add_anchor("probe_a2")
    ws.add_evidence(a1, OLD)
    ws.add_evidence(a1, NEW)
    ws.add_evidence(a2, NEW)
    recs = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()]
    by_anchor = [(r["anchor_id"], r["act"]) for r in recs]
    assert (a1.id, "supersede") in by_anchor
    assert all(r["act"] != "supersede" for r in recs if r["anchor_id"] == a2.id)