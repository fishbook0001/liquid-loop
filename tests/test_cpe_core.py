"""CPE 核心行为测试（精简版 — 只覆盖实际业务路径）。"""
import pytest
from liquid_loop.workspace import WorkspaceState, Anchor
from liquid_loop.cpe import CPERegularizer


@pytest.fixture
def cpe_state():
    s = WorkspaceState()
    a = Anchor(name="测试锚点", description="CPE测试")
    s.anchors.append(a)
    return s, a


class TestCPERegularize:
    def test_pass_new_direction(self, cpe_state):
        """全新方向 → PASS"""
        s, a = cpe_state
        reg = CPERegularizer(s, mode="normal")
        assert reg.regularize(a.name, "全新洞察方向")["action"] == "PASS"

    def test_merge_exact_duplicate(self, cpe_state):
        """与现有证据完全一致 → MERGE"""
        s, a = cpe_state
        s.add_evidence(a, "液环通过自组织机制实现记忆演化")
        reg = CPERegularizer(s, mode="normal")
        assert reg.regularize(a.name, "液环通过自组织机制实现记忆演化")["action"] == "MERGE"

    def test_deviation_flagged(self, cpe_state):
        """偏离现有锚点方向 → 非 PASS（FLAG/BLOCK/EVOLVE）"""
        s, a = cpe_state
        for _ in range(3):
            s.add_evidence(a, "液环自组织管理记忆演化核心机制")
        reg = CPERegularizer(s, mode="normal")
        result = reg.regularize(a.name, "深度学习向量嵌入推荐算法优化排序")
        assert result["action"] != "PASS"

    def test_aggregate_anchor_exempt(self):
        """聚合型锚点（distill/principle）→ generalization_erosion 豁免"""
        s = WorkspaceState()
        a = Anchor(name="distill")
        s.anchors.append(a)
        for i in range(10):
            s.add_evidence(a, f"完全不同的主题内容编号{i}无关键词重叠")
        reg = CPERegularizer(s)
        warnings = reg.scan_erosion()
        distill_gen = [w for w in warnings
                       if w.get("type") == "generalization_erosion" and w.get("anchor") == "distill"]
        assert len(distill_gen) == 0

    def test_force_reduces_severity(self, cpe_state):
        """force=True 不比 force=False 更严厉"""
        s, a = cpe_state
        s.add_evidence(a, "液环自组织机制证据A")
        s.add_evidence(a, "液环成核一致性证据B")
        reg = CPERegularizer(s, mode="normal")
        normal = reg.regularize(a.name, "深度学习向量嵌入", force=False)
        forced = reg.regularize(a.name, "深度学习向量嵌入", force=True)
        actions = {"PASS": 0, "FLAG": 1, "EVOLVE": 2, "BLOCK": 3}
        assert actions.get(forced["action"], 0) <= actions.get(normal["action"], 3)
