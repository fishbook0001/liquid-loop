"""CLM 三机制落地回归（军师 #05 candidate01–03）。"""
import pytest

from liquid_loop.context_cost import ModelConstants, prefix_reuse_flops
from liquid_loop.context_edit_gate import apply_edit, counts_as_real_edit
from liquid_loop.editable_context import (
    ContextParseError, mirror_context, reconcile,
)


def _messages():
    return [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "TASK"},
        {"role": "assistant", "content": "working", "tool_calls": [
            {"id": "c1", "function": {"name": "search", "arguments": "{\"q\":\"x\"}"}}
        ]},
        {"role": "tool", "tool_call_id": "c1", "content": "result"},
        {"role": "assistant", "content": "done"},
    ]


def test_mirror_roundtrip_preserves_protected_prefix():
    msgs = _messages()
    mirror = mirror_context(msgs, protect=2)
    assert "SYS" not in mirror.text and "TASK" not in mirror.text
    assert "[[CTX_TURN 1 role=assistant]]" in mirror.text
    out = mirror.reconcile(mirror.text)
    assert out[0] == msgs[0] and out[1] == msgs[1]
    assert [m["role"] for m in out] == [m["role"] for m in msgs]
    assert out[2]["tool_calls"][0]["id"] == "c1"
    assert out[3]["tool_call_id"] == "c1"


def test_tool_result_cannot_be_removed():
    mirror = mirror_context(_messages(), protect=2)
    kept, skipping = [], False
    for line in mirror.text.splitlines():
        if line.startswith("[[CTX_TURN 2 role=tool]]"):
            skipping = True
            continue
        if line.startswith("[[CTX_TURN 3 role=assistant]]"):
            skipping = False
        if not skipping:
            kept.append(line)
    with pytest.raises(ContextParseError):
        reconcile("\n".join(kept), mirror.protected, mirror.templates)


def test_edit_can_rewrite_tool_result_without_breaking_pair():
    mirror = mirror_context(_messages(), protect=2)
    text = mirror.text.replace("\nresult", "\ncompacted result")
    out = reconcile(text, mirror.protected, mirror.templates)
    assert out[3]["content"] == "compacted result"


def test_fit_gate_allows_only_within_budget():
    assert apply_edit(12000, 11800, 16000, "fit").allowed
    assert apply_edit(12000, 15000, 16000, "fit").allowed
    assert not apply_edit(12000, 17000, 16000, "fit").allowed
    assert not apply_edit(12000, 12001, 0, "fit").allowed


def test_shrink_gate_forbids_any_growth():
    assert apply_edit(12000, 11000, 16000, "shrink").allowed
    assert not apply_edit(12000, 12001, 16000, "shrink").allowed


def test_trivial_diff_not_real_edit():
    assert not counts_as_real_edit(1000, 1005, 500)
    assert counts_as_real_edit(1000, 1040, 500)


def test_cost_append_only_has_no_reprefill():
    mc = ModelConstants(16, 4096)
    report = prefix_reuse_flops(
        [{"prompt_tokens": 1000, "generated_tokens": 100},
         {"prompt_tokens": 1100, "generated_tokens": 100}], mc)
    assert report.reprefill_tokens == 0
    assert report.cache_hit_tokens == 1000


def test_cost_mid_edit_reprefills_suffix():
    mc = ModelConstants(16, 4096)
    report = prefix_reuse_flops(
        [{"prompt_tokens": 1000, "generated_tokens": 100},
         {"prompt_tokens": 950, "generated_tokens": 100}],
        mc, edit_spans=[{"turn": 1, "at": 400}])
    assert report.reprefill_tokens == 600
    assert report.total_flops > 0


def test_cost_edit_near_start_costs_more_than_near_end():
    mc = ModelConstants(16, 4096)
    base = [{"prompt_tokens": 1000, "generated_tokens": 100},
            {"prompt_tokens": 950, "generated_tokens": 100}]
    early = prefix_reuse_flops(base, mc, edit_spans=[{"turn": 1, "at": 100}])
    late = prefix_reuse_flops(base, mc, edit_spans=[{"turn": 1, "at": 900}])
    assert early.reprefill_tokens > late.reprefill_tokens
