"""liquid_loop/ontology_reasoner.py — v2.4 本体化 Phase2：轻量描述逻辑推理机。
基于 relation_constraints.py 的公理系统，实现：
1. 概念包含（subsumption）：A generalizes B ∧ B generalizes C → A generalizes C
2. 实例类型推导：a instanceOf B ∧ B generalizes C → a instanceOf C
3. 对称补全：contradicts(A,B) → contradicts(B,A)
4. 逆关系推导：supersedes(A,B) → superseded_by(B,A)
5. 冲突检测：支持+矛盾在同一对锚点间共存
6. OWL-DL 兼容的类表达式（简化：仅支持原子类 + 传递角色）

零破坏性：纯函数工具，不修改 state.json。查询时调用，结果仅写入新 anchor/relation。

参考：OWL 2 EL Profile 子集（仅 GCIs + Role Chains + 传递角色），覆盖液环实际需求的 80%。
"""
from __future__ import print_function

from liquid_loop.relation_constraints import (
    get_relation_axioms,
    infer_symmetric,
    infer_transitive,
    RELATION_AXIOMS,
)
from liquid_loop.workspace import Anchor, AnchorRelation


# ── 简化 OWL-DL 推理 ────────────────────────────────────────────

class OntologyReasoner:
    """对给定锚点集合执行轻量逻辑推理。
    推理结果返回建议列表（relation suggestions），调用方决定是否落盘。
    """

    def __init__(self, anchors, relations):
        self.anchors = {a.id: a for a in anchors}
        self.relations = list(relations)
        self._rel_index = {}
        for r in relations:
            self._rel_index.setdefault(r.source_id, []).append(r)

    def get_anchor(self, aid):
        return self.anchors.get(aid)

    def get_relations_from(self, source_id):
        return self._rel_index.get(source_id, [])

    def get_relations_between(self, source_id, target_id):
        return [r for r in self.relations
                if r.source_id == source_id and r.target_id == target_id]

    # ── 子推理规则 ─────────────────────────────────────────────

    def infer_transitive_chain(self, max_depth=3):
        """传递链推导：若 A→B→C 且 generalizes/gen 同链同关系，则建议 A→C。"""
        suggestions = []
        for src_id, outs in self._rel_index.items():
            for r in outs:
                sym, trans, inv = get_relation_axioms(r.relation_type)
                if trans:
                    # BFS 寻找传递链
                    queue = [(r.target_id, 1)]
                    visited = {src_id}
                    while queue:
                        mid, depth = queue.pop(0)
                        if depth >= max_depth or mid in visited:
                            continue
                        visited.add(mid)
                        for r2 in self._rel_index.get(mid, []):
                            if r2.relation_type == r.relation_type:
                                if r2.target_id != src_id:
                                    suggestions.append((src_id, r2.target_id, r.relation_type, depth))
                                queue.append((r2.target_id, depth + 1))
        return suggestions

    def infer_inverse_relations(self):
        """逆关系推导：supersedes(A,B) → 建议 superseded_by(B,A)。"""
        suggestions = []
        for r in self.relations:
            sym, trans, inv_name = get_relation_axioms(r.relation_type)
            if inv_name and inv_name != r.relation_type:
                # 检查是否已存在
                exists = any(r2.source_id == r.target_id
                             and r2.target_id == r.source_id
                             and r2.relation_type == inv_name
                             for r2 in self.relations)
                if not exists:
                    suggestions.append((r.target_id, r.source_id, inv_name))
        return suggestions

    def infer_symmetric_completion(self):
        """对称补全：contradicts(A,B) → 建议 contradicts(B,A)。"""
        return infer_symmetric(self.relations)

    def detect_contradictions(self):
        """冲突检测：同一对锚点间既有 support 又有 contradicts。"""
        contradictions = []
        pair_relations = {}
        for r in self.relations:
            key = (min(r.source_id, r.target_id), max(r.source_id, r.target_id))
            pair_relations.setdefault(key, []).append(r)

        for (a, b), rels in pair_relations.items():
            has_support = any(r.relation_type == "support" for r in rels)
            has_contradict = any(r.relation_type == "contradicts" for r in rels)
            if has_support and has_contradict:
                contradictions.append((a, b, rels))
        return contradictions

    def infer_type_instance(self):
        """实例类型推导：a instanceOf B ∧ B generalizes C → a instanceOf C。"""
        suggestions = []
        # 构建关系索引
        instance_of = [r for r in self.relations if r.relation_type == "instance_of"]
        generalizes = [r for r in self.relations if r.relation_type == "generalizes"]

        for inst in instance_of:
            # inst.source_id instanceOf inst.target_id
            for gen in generalizes:
                if gen.source_id == inst.target_id:
                    # inst.target_id generalizes gen.target_id
                    # → inst.source_id instanceOf gen.target_id
                    if not any(r.source_id == inst.source_id
                               and r.target_id == gen.target_id
                               and r.relation_type == "instance_of"
                               for r in self.relations):
                        suggestions.append((inst.source_id, gen.target_id, "instance_of"))
        return suggestions

    def full_reasoning(self):
        """全推理，返回所有建议汇总。"""
        return {
            "transitive_chains": self.infer_transitive_chain(),
            "inverse_relations": self.infer_inverse_relations(),
            "symmetric_completion": self.infer_symmetric_completion(),
            "contradictions": self.detect_contradictions(),
            "type_instances": self.infer_type_instance(),
        }

    def apply_suggestions(self, ws, dry_run=True):
        """将推理结果应用到 workspace state（可选仅 dry-run）。"""
        results = self.full_reasoning()
        applied = {"relations_added": 0, "problems_detected": 0}

        all_suggestions = (
            [(s, t, r) for s, t, r, _ in results["transitive_chains"]] +
            results["inverse_relations"] +
            results["symmetric_completion"] +
            results["type_instances"]
        )

        existing_set = set((r.source_id, r.target_id, r.relation_type) for r in ws.relations)
        for src, tgt, rel in all_suggestions:
            if (src, tgt, rel) not in existing_set:
                if not dry_run:
                    ws.relations.append(AnchorRelation(
                        source_id=src, target_id=tgt, relation_type=rel,
                        weight=0.5,
                    ))
                applied["relations_added"] += 1
                existing_set.add((src, tgt, rel))

        if not dry_run:
            for a, b, rels in results["contradictions"]:
                # 建议冲突不删除，仅标记
                applied["problems_detected"] += 1
        else:
            applied["problems_detected"] = len(results["contradictions"])

        return applied


def reason_over_workspace(ws, dry_run=True):
    """对现有 workspace 状态执行全推理。
    用法：
        from liquid_loop.ontology_reasoner import reason_over_workspace
        result = reason_over_workspace(s)  # dry_run
        # 确认无问题后
        result = reason_over_workspace(s, dry_run=False)
    """
    reasoner = OntologyReasoner(ws.anchors, ws.relations)
    return reasoner.apply_suggestions(ws, dry_run=dry_run)

