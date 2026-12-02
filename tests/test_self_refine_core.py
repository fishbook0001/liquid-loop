"""SelfRefineEngine 核心行为测试（精简版）。"""
import pytest
from liquid_loop.workspace import WorkspaceState, Anchor, AnchorRelation
from liquid_loop.self_refine import SelfRefineEngine


@pytest.fixture
def sre_state():
    s = WorkspaceState()
    a = Anchor(name="测试锚点", description="SRE测试")
    s.anchors.append(a)
    return s, a


class TestSelfRefine:
    def test_no_evidences_returns_empty(self):
        s = WorkspaceState()
        assert SelfRefineEngine(s).generate_probes() == []

    def test_probes_generated_from_evidences(self, sre_state):
        s, a = sre_state
        s.add_evidence(a, "液环通过自组织机制实现记忆演化")
        probes = SelfRefineEngine(s).generate_probes()
        assert len(probes) >= 1
        assert any(p["type"] == "fact" for p in probes)

    def test_run_returns_structure(self, sre_state):
        s, a = sre_state
        s.add_evidence(a, "证据内容ABC")
        result = SelfRefineEngine(s).run()
        if "message" not in result:
            assert "total" in result and "pass_rate" in result

    def test_relation_probe_generated(self):
        s = WorkspaceState()
        a1, a2 = Anchor(name="A"), Anchor(name="B")
        s.anchors.extend([a1, a2])
        s.relations.append(AnchorRelation(source_id=a1.id, target_id=a2.id, relation_type="depends_on"))
        s.add_evidence(a1, "证据A")
        probes = SelfRefineEngine(s).generate_probes()
        rel = [p for p in probes if p["type"] == "relation"]
        assert len(rel) >= 1 and "A" in rel[0]["question"] and "B" in rel[0]["question"]
