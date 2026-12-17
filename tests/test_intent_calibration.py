"""校准样本采集：pending 行不进校准集，已确认行喂给 conformal.calibrate。"""

from __future__ import annotations

import pytest

from liquid_loop.intent import calibration, sidecar


def test_pending_row_excluded_from_samples(tmp_path):
    log = tmp_path / "c.jsonl"
    calibration.record({"a": 0.7, "b": 0.3}, label="", pending=True, log=str(log))
    assert calibration.load_samples(str(log)) == []


def test_confirmed_row_loaded_with_probs(tmp_path):
    log = tmp_path / "c.jsonl"
    calibration.record({"a": 0.7, "b": 0.3}, label="query", pending=False, log=str(log))
    samples = calibration.load_samples(str(log))
    assert len(samples) == 1
    probs, label = samples[0]
    assert label == "query"
    assert probs["a"] == pytest.approx(0.7)


def test_sidecar_records_pending_row(monkeypatch, tmp_path):
    monkeypatch.setenv("LIQUID_INTENT_CALIBRATION_LOG", str(tmp_path / "c.jsonl"))
    record = sidecar.observe_turn("继续")
    assert "probs" in record
    assert calibration.load_samples(str(tmp_path / "c.jsonl")) == []
