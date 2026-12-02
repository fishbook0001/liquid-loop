"""workspace_ops 核心行为测试（精简版 — 只验证关键不变量）。"""
import pytest
from datetime import datetime, timezone, timedelta
from liquid_loop.workspace import WorkspaceState, Memory


class TestWorkspaceOps:
    def test_two_same_content_nucleates(self):
        """同锚点 2 条一致证据 → 自动成核"""
        s = WorkspaceState()
        a = s.add_anchor("成核")
        s.add_evidence(a, "测试内容XYZ")
        assert len(s.memories) == 0
        s.add_evidence(a, "测试内容XYZ")
        assert len(s.memories) == 1

    def test_dedup_reuses_evidence(self):
        """同锚点+同内容+同agent + dedup=True → 复用不新增"""
        s = WorkspaceState()
        a = s.add_anchor("去重")
        e1 = s.add_evidence(a, "去重内容XYZ", agent_id="agent1", dedup=True)
        e2 = s.add_evidence(a, "去重内容XYZ", agent_id="agent1", dedup=True)
        assert e1.id == e2.id
        assert len(s.evidences) == 1

    def test_evict_expired_temp(self):
        """tier=temp 过期 → 被 evict"""
        s = WorkspaceState()
        m = Memory(content="过期临时", tier="temp",
                   expires_at=(datetime.now(timezone.utc) - timedelta(hours=1)).isoformat())
        m.evidence_ids = []
        s.memories.append(m)
        assert s.evict_expired() == 1 and len(s.memories) == 0

    def test_register_recall_bumps_hits(self):
        """register_recall 正确增加 recall_hits"""
        s = WorkspaceState()
        a = s.add_anchor("召回")
        e = s.add_evidence(a, "召回内容")
        assert e.recall_hits == 0
        s.register_recall([e.id], used=True)
        assert e.recall_hits == 1

    def test_step_preserves_references(self):
        """step 后证据引用不破坏"""
        s = WorkspaceState()
        a = s.add_anchor("动力学")
        s.add_evidence(a, "证据A")
        s.add_evidence(a, "证据A")
        assert len(s.memories) == 1
        s.step(dt=10, decay_rate=0.05)
        for m in s.memories:
            for eid in m.evidence_ids:
                assert any(ev.id == eid for ev in s.evidences)

    def test_empty_content_rejected(self):
        """空内容被门控拒绝"""
        s = WorkspaceState()
        a = s.add_anchor("门控")
        with pytest.raises((ValueError, RuntimeError)):
            s.add_evidence(a, "")
