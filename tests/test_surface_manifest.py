"""三动作面 manifest 等价断言（蒸馏 RoboAgentLab，军师 #03 candidate01）。"""
import json

import pytest

from liquid_loop.tool_self_report import (
    ToolDef, ToolRegistry, UnsupportedSurfaceError, UnknownToolError,
    SURFACES, get_registry,
)


def _registry():
    reg = ToolRegistry()
    reg.register(ToolDef(name="memory_write", description="write",
                         parameters={"summary": {"type": "string"}}, risk="low"))
    reg.register(ToolDef(name="access_sweep", description="sweep",
                         parameters={"dry_run": {"type": "boolean"}}, risk="medium"))
    return reg


def test_same_canonical_across_three_surfaces():
    reg = _registry()
    args = {"summary": "x", "tags": ["a", "b"]}
    canon = [reg.render_surface("memory_write", s, args)["canonical"] for s in SURFACES]
    assert all(c == canon[0] for c in canon)
    assert canon[0]["args"] == {"summary": "x", "tags": ["a", "b"]}


def test_manifest_contains_three_surfaces_per_tool():
    reg = _registry()
    payload = json.loads(reg.export_surface_manifest())
    assert payload["surfaces"] == list(SURFACES)
    assert {t["name"] for t in payload["tools"]} == {"memory_write", "access_sweep"}
    for t in payload["tools"]:
        assert set(t["surfaces"]) == set(SURFACES)
        assert t["schema_digest"]


def test_equivalence_report_passes():
    rep = _registry().surface_equivalence_report({"dry_run": True})
    assert rep["ok"] is True
    assert rep["total"] == 2
    assert rep["mismatches"] == []


def test_unsupported_surface_is_explicit():
    with pytest.raises(UnsupportedSurfaceError):
        _registry().render_surface("memory_write", "mqtt")
    with pytest.raises(UnknownToolError):
        _registry().render_surface("no_such_tool", "tools")


def test_default_registry_is_equivalent():
    rep = get_registry().surface_equivalence_report()
    assert rep["ok"], rep["mismatches"]
