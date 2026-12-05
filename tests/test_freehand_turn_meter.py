"""FreeHand 每轮计量原语的回归测试（turn_meter）。"""
import pytest

from liquid_loop.turn_meter import TurnMeter, status_for


def _m(**kw):
    kw.setdefault("window_tokens", 200_000)
    return TurnMeter(**kw)


def test_status_line_matches_freehand_shape():
    m = _m(max_cost_usd=2.0)
    m.observe(context_tokens=41_203, input_tokens=88_110, cached_tokens=60_032,
              output_tokens=2_140, cost_usd=0.42, elapsed_s=216, turn=7)
    line = m.status_line()
    assert line.startswith("[harness] turn 7 | context 41,203 / 200,000 tokens")
    assert "total in 88,110 (cached 60,032) out 2,140" in line
    assert "| $0.42 |" in line
    assert line.endswith("3.6 min elapsed")


def test_unknown_cost_does_not_fake_zero():
    m = _m()
    m.observe(cost_usd=None, cost_known=False, context_tokens=1000)
    assert "$" not in m.status_line()
    assert m.snap.cost_known is False


def test_observe_accumulates_totals():
    m = _m()
    m.observe(input_tokens=100, output_tokens=10, cost_usd=0.1, elapsed_s=5)
    s = m.observe(input_tokens=50, output_tokens=5, cost_usd=0.2, elapsed_s=7)
    assert s.turn == 2 and s.input_tokens == 150 and s.output_tokens == 15
    assert s.cost_usd == pytest.approx(0.3) and s.elapsed_s == pytest.approx(12)


def test_continue_inside_safe_band():
    m = _m(max_cost_usd=10.0)
    m.observe(context_tokens=20_000, cost_usd=0.5)
    assert m.advice_band() == "ok"
    assert m.advise()[0] == "continue"


def test_soft_context_compresses():
    m = _m()
    m.observe(context_tokens=170_000)
    assert m.advice_band() == "soft"
    action, why = m.advise()
    assert action == "compress" and "context 85%" in why


def test_hard_context_compresses():
    m = _m()
    m.observe(context_tokens=190_000)
    assert m.advice_band() == "hard"
    assert m.advise()[0] == "compress"


def test_small_tier_compresses_earlier():
    big = _m()
    small = _m(model_tier="small")
    for m in (big, small):
        m.observe(context_tokens=120_000)
    assert big.advise()[0] == "continue"
    assert small.advise()[0] == "compress"


def test_cost_hard_stops_even_with_empty_context():
    m = _m(max_cost_usd=1.0)
    m.observe(context_tokens=10_000, cost_usd=0.96)
    assert m.advice_band() == "hard"
    action, why = m.advise()
    assert action == "stop" and "成本已用 96%" in why
    assert m.should_stop()[0] is False


def test_max_turns_stop_beats_compression():
    m = _m(max_turns=3)
    for _ in range(3):
        m.observe(context_tokens=10_000)
    stopped, why = m.should_stop()
    assert stopped and "max_turns=3" in why
    assert m.advise()[0] == "stop"


def test_max_cost_hard_stop():
    m = _m(max_cost_usd=0.5)
    m.observe(cost_usd=0.5)
    stopped, why = m.should_stop()
    assert stopped and "max_cost_usd=0.5" in why


def test_no_window_means_zero_ratio_not_crash():
    m = TurnMeter()
    m.observe(context_tokens=999_999)
    assert m.context_ratio() == 0.0
    assert m.advise()[0] == "continue"


def test_invalid_tier_rejected():
    with pytest.raises(ValueError):
        TurnMeter(model_tier="huge")


def test_soft_above_hard_rejected():
    with pytest.raises(ValueError):
        TurnMeter(soft_context=0.95, hard_context=0.8)


def test_status_for_is_deterministic():
    turns = [{"context_tokens": 170_000, "input_tokens": 10, "cost_usd": 0.1, "elapsed_s": 30}]
    a = status_for(turns, window_tokens=200_000, max_cost_usd=5.0)
    b = status_for(turns, window_tokens=200_000, max_cost_usd=5.0)
    assert a == b
    assert a["action"] == "compress" and a["band"] == "soft"
