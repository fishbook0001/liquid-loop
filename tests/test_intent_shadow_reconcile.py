"""影子 outcome 自动回填：按当前证据状态推导 confirmed/rejected；活跃目标保持 pending。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from liquid_loop.intent import shadow


def _seed_pending(p, log_id: str = "l1", target: str = "e1", anchor: str = "a1",
                  act: str = "supersede") -> None:
    row = {
        "log_id": log_id, "ts": "2026-12-17T00:00:00", "anchor_id": anchor,
        "agent_id": "", "new_head": "x", "outcome": "", "engine": "gate",
        "act": act, "decision": act, "score": 0.9, "target": target, "gate_detail": {},
    }
    p.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")


def _ev(eid: str, sup: str = "", inv: str = "") -> SimpleNamespace:
    return SimpleNamespace(id=eid, superseded_by=sup, invalidated_at=inv)


def test_reconcile_confirmed_when_target_superseded(tmp_path):
    p = tmp_path / "shadow.jsonl"
    _seed_pending(p)
    res = shadow.reconcile("a1", [_ev("e1", sup="w1")], log=str(p))
    assert res["confirmed"] == 1 and res["reconciled"] == 1
    stats = shadow.stats(str(p))
    assert stats["backfilled"] == 1 and stats["precision"] == 1.0


def test_reconcile_rejected_when_target_invalidated(tmp_path):
    p = tmp_path / "shadow.jsonl"
    _seed_pending(p)
    res = shadow.reconcile("a1", [_ev("e1", inv="2026-12-17T00:00:00")], log=str(p))
    assert res["rejected"] == 1 and res["reconciled"] == 1
    stats = shadow.stats(str(p))
    assert stats["backfilled"] == 1 and stats["precision"] == 0.0


def test_reconcile_leaves_active_target_pending(tmp_path):
    p = tmp_path / "shadow.jsonl"
    _seed_pending(p)
    res = shadow.reconcile("a1", [_ev("e1")], log=str(p))
    assert res["pending"] == 1 and res["reconciled"] == 0
    assert shadow.stats(str(p))["backfilled"] == 0


def test_reconcile_missing_target_stays_pending(tmp_path):
    p = tmp_path / "shadow.jsonl"
    _seed_pending(p)
    res = shadow.reconcile("a1", [_ev("other")], log=str(p))
    assert res["pending"] == 1 and res["reconciled"] == 0


def test_reconcile_missing_log_is_noop(tmp_path):
    res = shadow.reconcile("a1", [], log=str(tmp_path / "nope.jsonl"))
    assert res == {"reconciled": 0, "confirmed": 0, "rejected": 0, "pending": 0}


def test_reconcile_state_groups_by_anchor(tmp_path):
    p = tmp_path / "shadow.jsonl"
    rows = [
        {"log_id": "l1", "ts": "2026-12-17T00:00:00", "anchor_id": "a1", "agent_id": "",
         "new_head": "x", "outcome": "", "engine": "gate", "act": "supersede",
         "decision": "supersede", "score": 0.9, "target": "e1", "gate_detail": {}},
        {"log_id": "l2", "ts": "2026-12-17T00:00:00", "anchor_id": "a2", "agent_id": "",
         "new_head": "x", "outcome": "", "engine": "gate", "act": "supersede",
         "decision": "supersede", "score": 0.9, "target": "e2", "gate_detail": {}},
    ]
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                 encoding="utf-8")
    state = {"evidences": [
        {"id": "e1", "anchor_id": "a1", "superseded_by": "w1", "invalidated_at": ""},
        {"id": "e2", "anchor_id": "a2", "superseded_by": "",
         "invalidated_at": "2026-12-17T00:00:00"},
    ]}
    res = shadow.reconcile_state(state, log=str(p))
    assert res["confirmed"] == 1 and res["rejected"] == 1 and res["reconciled"] == 2


def test_reconcile_state_accepts_object_state(tmp_path):
    p = tmp_path / "shadow.jsonl"
    _seed_pending(p, target="e1", anchor="a1")
    state = SimpleNamespace(evidences=[
        SimpleNamespace(id="e1", anchor_id="a1", superseded_by="w1", invalidated_at="")
    ])
    res = shadow.reconcile_state(state, log=str(p))
    assert res["confirmed"] == 1 and res["reconciled"] == 1
