"""依赖关系上的失效候选扇出（STALE/CUPMem Type II propagated conflict 的本地规则映射）。

只扩大待裁定候选集：给定已变化的上游节点，沿 `depends_on` / `required_by` 逆依赖边
找到可能受影响的下游节点。模块不删除、不取代、不改写任何记忆；最终退役决定仍交
写入期裁定器。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Optional


@dataclass(frozen=True)
class FanoutResult:
    """候选扇出结果：受影响节点与可审计的遍历边。"""

    root_id: str
    affected_ids: list[str] = field(default_factory=list)
    edges: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _relation_parts(rel: Any) -> tuple[str, str, str]:
    if isinstance(rel, dict):
        return (
            str(rel.get("source_id") or ""),
            str(rel.get("target_id") or ""),
            str(rel.get("relation_type") or "").strip().lower(),
        )
    return (
        str(getattr(rel, "source_id", "") or ""),
        str(getattr(rel, "target_id", "") or ""),
        str(getattr(rel, "relation_type", "") or "").strip().lower(),
    )


def _dependency_edge(rel: Any) -> Optional[tuple[str, str, str]]:
    """返回 (依赖方, 被依赖方, 关系类型)；非依赖边返回 None。"""
    source_id, target_id, relation_type = _relation_parts(rel)
    if relation_type == "depends_on":
        return source_id, target_id, relation_type
    if relation_type == "required_by":
        # depends_on(A→B) 的逆关系为 required_by(B→A)。
        return target_id, source_id, relation_type
    return None


def expand_dependent_candidates(
    changed_id: str,
    relations: Iterable[Any],
    max_depth: int = 3,
) -> FanoutResult:
    """沿逆依赖边收集受 changed_id 影响的候选节点。

    Args:
        changed_id: 已变化的上游被依赖节点。
        relations: 锚点关系列表，支持 AnchorRelation 对象或 dict。
        max_depth: 依赖链最大遍历深度；小于 1 时不展开。
    """
    root_id = str(changed_id or "")
    if not root_id or max_depth < 1:
        return FanoutResult(root_id=root_id)

    visited = {root_id}
    queue: list[tuple[str, int]] = [(root_id, 0)]
    affected: list[str] = []
    edges: list[dict[str, Any]] = []

    while queue:
        node, depth = queue.pop(0)
        if depth >= max_depth:
            continue
        for rel in relations:
            edge = _dependency_edge(rel)
            if not edge:
                continue
            dependent_id, dependency_id, relation_type = edge
            if node != dependency_id or dependent_id in visited:
                continue
            visited.add(dependent_id)
            affected.append(dependent_id)
            edges.append(
                {
                    "dependent_id": dependent_id,
                    "dependency_id": dependency_id,
                    "relation_type": relation_type,
                    "depth": depth + 1,
                }
            )
            queue.append((dependent_id, depth + 1))

    return FanoutResult(root_id=root_id, affected_ids=affected, edges=edges)
