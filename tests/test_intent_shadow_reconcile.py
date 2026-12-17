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
