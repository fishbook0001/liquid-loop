"""StructMem / JAMEL 两个落地原语的回归测试。"""
import json

from liquid_loop.novelty_gate import CoverageNoveltyGate
from liquid_loop.retrieval_benchmark import run_retained_ab_eval
from liquid_loop.structured_memory import StructuredMemory

BASE = 1_760_000_000


def _ev(id_, ts, facts, inter=None, anchors=None, conflict=False):
    return {"id": id_, "ts": BASE + ts, "source": "s", "conflict": conflict,
            "facts": [{"kind": "event", "text": t, "entities": e} for t, e in facts],
            "interactions": inter or [], "anchors": anchors or []}


def test_event_binds_two_perspectives_with_shared_timestamp(tmp_path):
    m = StructuredMemory(tmp_path / "m.json")
    r = m.add_event({"id": "e1", "ts": BASE, "source": "chat",
                     "facts": [{"text": "预算定为 30 万", "entities": ["预算"]}],
                     "interactions": [{"kind": "praise", "text": "你干得不错", "with": ["张伟"]}]})
    assert r["ok"] and r["id"] == "e1"
    assert set(r["anchors"]) == {"预算", "张伟"}
    rec = m.events[0]
    assert rec["ts"] == rec["mentioned_at"] == BASE
    assert rec["facts"] and rec["interactions"]


def test_empty_event_rejected(tmp_path):
    assert StructuredMemory(tmp_path / "m.json").add_event({"ts": BASE})["ok"] is False


def test_window_not_reached_keeps_buffer(tmp_path):
    m = StructuredMemory(tmp_path / "m.json", window_seconds=3600)
    m.add_event(_ev("e1", 0, [("预算 30 万", ["预算"])]))
    m.add_event(_ev("e2", 60, [("预算砍到 20 万", ["预算"])]))
    out = m.consolidate(now=BASE + 120)
    assert out["reason"] == "window_not_reached" and out["summaries"] == []


def test_consolidate_builds_cross_event_summary(tmp_path):
    m = StructuredMemory(tmp_path / "m.json", window_seconds=3600, min_shared=1)
    m.add_event(_ev("e1", 0, [("预算 30 万", ["预算", "张伟"])]))
    m.add_event(_ev("e2", 600, [("预算砍到 20 万", ["预算", "张伟"])],
                    inter=[{"kind": "request", "text": "再压一压", "with": ["张伟"]}]))
    out = m.consolidate(now=BASE + 7200)
    assert out["consumed"] == 2 and len(out["summaries"]) >= 1
    s = out["summaries"][0]
    assert set(s["members"]) == {"e1", "e2"}
    assert "预算 30 万" in s["narrative"] and "预算砍到 20 万" in s["narrative"]
    assert s["span"]["start"].endswith("Z")


def test_summary_retains_both_sources_and_conflict_flag(tmp_path):
    m = StructuredMemory(tmp_path / "m.json", window_seconds=3600, min_shared=1)
    m.add_event(_ev("e1", 0, [("预算 30 万", ["预算"])]))
    m.add_event(_ev("e2", 600, [("预算砍到 20 万", ["预算"])], conflict=True))
    out = m.consolidate(now=BASE + 7200)
    s = out["summaries"][0]
    records = {r["event"]: r["text"] for r in s["fact_records"]}
    assert records["e1"] == "预算 30 万"
    assert records["e2"] == "预算砍到 20 万"
    assert s["unresolved"] is True


def test_false_relation_suppressed_when_anchors_thin(tmp_path):
    m = StructuredMemory(tmp_path / "m.json", window_seconds=1, min_shared=2)
    m.add_event(_ev("e1", 0, [("甲提到预算", ["预算"])]))
    m.add_event(_ev("e2", 10, [("乙提到预算", ["预算"])]))
    out = m.consolidate(now=BASE + 10_000)
    assert out["summaries"] == [] and out["consumed"] == 0


def test_span_limit_suppresses(tmp_path):
    m = StructuredMemory(tmp_path / "m.json", window_seconds=1, min_shared=1, max_span=60)
    m.add_event(_ev("e1", 0, [("预算初稿", ["预算"])]))
    m.add_event(_ev("e2", 3600, [("预算定稿", ["预算"])]))
    assert m.consolidate(now=BASE + 20_000)["summaries"] == []


def test_recall_prefers_summary_layer(tmp_path):
    m = StructuredMemory(tmp_path / "m.json", window_seconds=1, min_shared=1)
    m.add_event(_ev("e1", 0, [("预算 30 万", ["预算"])]))
    m.add_event(_ev("e2", 10, [("预算砍到 20 万", ["预算"])]))
    m.consolidate(now=BASE + 10_000)
    hits = m.recall("预算最后定了多少", top_k=3)
    assert hits[0]["type"] == "summary"
    assert "预算砍到 20 万" in hits[0]["text"]


def test_persistence_roundtrip(tmp_path):
    p = tmp_path / "m.json"
    m = StructuredMemory(p)
    m.add_event(_ev("e1", 0, [("预算 30 万", ["预算"])]))
    again = StructuredMemory(p)
    assert len(again.events) == 1 and again.events[0]["id"] == "e1"
    assert json.loads(p.read_text(encoding="utf-8"))["events"]


def test_novelty_first_time_then_repeat(tmp_path):
    p = tmp_path / "n.json"
    g = CoverageNoveltyGate(p)
    a = g.observe({"id": "i1", "task_tags": ["军师调研"], "invocation": "junshi.quick_scan"})
    b = g.observe({"id": "i1", "task_tags": ["军师调研"], "invocation": "junshi.quick_scan"})
    assert a["novel"] is True and a["reward"] == 1
    assert b["novel"] is False and b["duplicate_of"] == "i1"


def test_novelty_never_reopens_after_restart(tmp_path):
    p = tmp_path / "n.json"
    CoverageNoveltyGate(p).observe({"id": "i1", "task_tags": ["军师调研"]})
    again = CoverageNoveltyGate(p).observe({"id": "i2", "task_tags": ["军师调研"]})
    assert again["novel"] is False


def test_novelty_detects_partial_overlap(tmp_path):
    p = tmp_path / "n.json"
    g = CoverageNoveltyGate(p)
    g.observe({"id": "i1", "task_tags": ["军师调研"]})
    out = g.observe({"id": "i2", "task_tags": ["军师调研", "记忆机制"]})
    assert out["novel"] is True and out["n_new"] >= 1


def test_novelty_no_units(tmp_path):
    assert CoverageNoveltyGate(tmp_path / "n.json").observe({"id": "x"})["ok"] is False


def test_ab_harness_sees_gain(tmp_path):
    cases = [{"id": "c%d" % i} for i in range(6)]

    def runner(retained, case):
        return {"success": 1 if retained else 0, "steps": 1, "cost": 0.0}

    out = run_retained_ab_eval(cases, runner, min_pairs=5)
    assert out["pairs"] == 6 and out["decision"] in ("improved", "retain")
