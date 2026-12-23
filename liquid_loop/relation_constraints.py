"""关系公理系统：锚点间关系的逻辑属性定义。

## 输入 / 输出槽位
- 输入：关系名与两端锚点；输出对称 / 传递 / 逆关系可推出的结论。
- 公理注册表：``RELATION_AXIOMS``，每条关系登记（是否对称、是否传递、逆关系名或 None）。

## 现行判定条件
- 对称：A--[r]-->B ⇒ B--[r]-->A；传递：A--[r]-->B--[r]-->C ⇒ A--[r]-->C；逆：推出 B--[r']-->A。
- 仅作查询工具，不改变现有 relations 存储格式（零破坏性）。

## 历史与边界依据
- v2.4 本体化 Phase1；为后续 DL 推理机铺路。
"""
from __future__ import print_function



# ── 关系公理注册表 ──────────────────────────────────────────────
# 每条公理定义某 relation 是否具备对称/传递/逆属性。
# 推理时：若 A --[r]--> B，且 r 对称，则可推出 B --[r]--> A。
#         若 A --[r]--> B --[r]--> C，且 r 传递，则可推出 A --[r]--> C。
#         若 A --[r]--> B，且 r 有逆 r'，则可推出 B --[r']--> A。

RELATION_AXIOMS = {
    # 关系名: (是否对称, 是否传递, 逆关系名 or None)
    "support":          (False, False, None),
    "contradicts":      (True,  False, None),           # 对称：A contradict B ⟹ B contradict A
    "supersedes":       (False, True,  "superseded_by"), # 传递：A→B→C ⟹ A→C；逆：superseded_by
    "superseded_by":    (False, True,  "supersedes"),
    "generalizes":      (False, True,  "specializes"),  # 传递
    "specializes":      (False, True,  "generalizes"),
    "depends_on":       (False, True,  "required_by"),  # 传递：依赖链
    "required_by":      (False, True,  "depends_on"),
    "temporal":         (False, True,  None),           # 传递：时序链
    "belongs_to":       (False, True,  "has_member"),   # 传递
    "has_member":       (False, False, "belongs_to"),
    "instance_of":      (False, True,  "has_instance"), # 传递：A isInstanceOf B, B subClassOf C ⟹ A isInstanceOf C
    "has_instance":     (False, False, "instance_of"),
    "causes":           (False, True,  "caused_by"),     # 传递：因果链
    "caused_by":        (False, True,  "causes"),
    "derives_from":     (False, False, "source_of"),
    "source_of":        (False, False, "derives_from"),
    "replaces":         (False, False, "replaced_by"),
    "replaced_by":      (False, False, "replaces"),
    "contradiction":    (True,  False, None),           # 对称（成核对等）
    "neutral":          (True,  False, None),           # 对称
}


def get_relation_axioms(relation_name: str) -> tuple:
    """获取指定关系的公理属性。
    返回 (symmetric: bool, transitive: bool, inverse: str|None)
    """
    return RELATION_AXIOMS.get(relation_name, (False, False, None))


def is_symmetric(relation_name: str) -> bool:
    """查询关系公理中的对称性标记。"""
    return bool(get_relation_axioms(relation_name)[0])


def is_transitive(relation_name: str) -> bool:
    """查询关系公理中的传递性标记。"""
    return bool(get_relation_axioms(relation_name)[1])


def get_inverse(relation_name: str) -> str:
    """获取逆关系名。若不存在返回 relation_name 自身。"""
    inv = get_relation_axioms(relation_name)[2]
    return inv if inv else relation_name


def infer_symmetric(relations: list) -> list:
    """根据对称公理，为现有关系生成对称闭包（建议关系）。
    仅返回当前不存在的关系建议，不修改原始数据。
    """
    existing = set()
    for r in relations:
        existing.add((r.source_id, r.target_id, r.relation_type))
    suggestions = []
    for r in relations:
        if is_symmetric(r.relation_type) and (r.target_id, r.source_id, r.relation_type) not in existing:
            suggestions.append((r.target_id, r.source_id, r.relation_type))
    return suggestions


def infer_transitive(relations: list) -> list:
    """根据传递公理，为现有关系生成传递闭包建议。
    仅返回建议，不修改原始数据。
    """
    adj: dict[str, list[tuple[str, str]]] = {}
    for r in relations:
        if is_transitive(r.relation_type):
            adj.setdefault(r.source_id, []).append((r.target_id, r.relation_type))
    suggestions = []
    for src, outs in adj.items():
        for mid, rel in outs:
            for dst, rel2 in adj.get(mid, []):
                if rel == rel2 and (src, dst, rel) not in [(r.source_id, r.target_id, r.relation_type) for r in relations]:
                    suggestions.append((src, dst, rel))
    return suggestions


def relation_summary(relations: list) -> dict:
    """生成关系统计摘要。"""
    from collections import Counter
    counts = Counter(r.relation_type for r in relations)
    symmetric_count = sum(1 for r in relations if is_symmetric(r.relation_type))
    transitive_count = sum(1 for r in relations if is_transitive(r.relation_type) and r.relation_type != "relates_to")
    return {
        "total": len(relations),
        "by_type": dict(counts.most_common()),
        "symmetric": symmetric_count,
        "transitive": transitive_count,
        "suggested_via_symmetric": len(infer_symmetric(relations)),
        "suggested_via_transitive": len(infer_transitive(relations)),
    }
