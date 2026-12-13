"""Type II 传播失效候选扇出：纯规则遍历 + 调度器真实接活测试。

对应军师调研 junshi_doubao_20261212_01 · candidate02。
"""
from __future__ import annotations

from liquid_loop.workspace import AnchorRelation, WorkspaceState
from liquid_loop_orchestrator.invalidation_fanout import expand_dependent_candidates
from liquid_loop_orchestrator.memory_action import MemoryActionDispatcher


def test_fanout_traverses_transitive_dependency_edges():
    state = WorkspaceState()
    upstream = state.add_anchor("upstream", description="被依赖的上游状态")
    middle = state.add_anchor("middle", description="直接依赖节点")
    leaf = state.add_anchor("leaf", description="二级依赖节点")

    state.relations.append(
        AnchorRelation(middle.id, upstream.id, "depends_on")
    )
    state.relations.append(
        AnchorRelation(leaf.id, middle.id, "depends_on")
    )

    result = expand_dependent_candidates(upstream.id, state.relations, max_depth=3)

    assert result.affected_ids == [middle.id, leaf.id]
    assert [edge["depth"] for edge in result.edges] == [1, 2]
    assert {edge["dependency_id"] for edge in result.edges} == {upstream.id, middle.id}


def test_required_by_inverse_relation_traversal():
    state = WorkspaceState()
    upstream = state.add_anchor("upstream", description="被依赖的上游状态")
    dependent = state.add_anchor("dependent", description="逆关系中的依赖节点")

    # A --required_by--> B 与 B --depends_on--> A 互为逆关系。
    state.relations.append(
        AnchorRelation(upstream.id, dependent.id, "required_by")
    )

    result = expand_dependent_candidates(upstream.id, state.relations, max_depth=3)

    assert result.affected_ids == [dependent.id]


def test_dispatch_fanout_does_not_mutate_memory_state():
    state = WorkspaceState()
    upstream = state.add_anchor("upstream", description="被依赖的上游状态")
    dependent = state.add_anchor("dependent", description="直接依赖节点")
    evidence = state.add_evidence(upstream.id, "上游证据", agent_id="tester")

    state.relations.append(
        AnchorRelation(dependent.id, upstream.id, "depends_on")
    )
    relation_count_before = len(state.relations)

    dispatcher = MemoryActionDispatcher(state=state)
    result = dispatcher.dispatch(
        "expand_invalidation_candidates", changed_id=upstream.id, max_depth=3
    )

    assert result.ok is True
    assert result.result["affected_ids"] == [dependent.id]
    assert len(state.relations) == relation_count_before
    assert evidence.superseded_by == ""
    assert evidence.invalidated_at == ""
    assert evidence.archived is False
