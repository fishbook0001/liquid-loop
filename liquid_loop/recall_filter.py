"""液环召回相关性过滤（蒸馏自 RobSelf arXiv:2602.18822，落地 recall 过滤）

RobSelf 两大组件：
  ① 错位感知特征转换器：局部窗口搜索吸收空间错位（无需预对齐）
  ② 内容感知参考滤波器：按内容相似度保留/抑制参考（去噪）
蒸馏到液环 recall：在 jaccard 主相关性之外，加一层「内容感知 + 错位容忍」的
辅助相关性打分，并可选抑制近零权重噪声候选。

  - content_aware_weight：token 词频向量的余弦相似度（分布级相关性）。
    比 jaccard 更能识别「只共享个别稀有 token 的噪声候选」→ RobSelf 去噪。
  - aligned_score：错位容忍对齐分 = max(jaccard, 含容度(q⊆c), 含容度(c⊆q))。
    吸收查询与记忆间的措辞/语序错位（paraphrase / 子集包含），即 RobSelf ①。

零爆破半径设计：
  - 默认仅增强（给每条候选附加两个 metadata 字段），绝不重排 recall 顺序。
  - 仅当调用方显式给 θ∈(0,1) 时才抑制 content_aware_weight<θ 的噪声候选。
  - fail-open：异常由 caller 兜底（返回原样）。

零依赖：仅 Python 标准库（math, re, collections）。
"""
from __future__ import annotations

import math
import re
from collections import Counter

from .multihop_expansion import expand_multihop_evidence

# 与 server 同源的 token 切分
_TOKEN = re.compile(r"[一-鿿]|[a-zA-Z0-9]+")


def _tokens(s: str) -> list:
    return _TOKEN.findall(s or "")


def _vec(s: str) -> dict:
    """字符串 → 词频分布向量 {token: freq}。空串返回 {}。"""
    toks = _tokens(s)
    if not toks:
        return {}
    n = len(toks)
    c = Counter(toks)
    return {t: v / n for t, v in c.items()}


def cosine_dict(a: dict, b: dict) -> float:
    """两分布向量的余弦相似度（内容感知打分核心）。"""
    keys = set(a) | set(b)
    if not keys:
        return 0.0
    dot = sum(a.get(k, 0.0) * b.get(k, 0.0) for k in keys)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _jaccard_sets(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _containment_sets(a: set, b: set) -> float:
    """重叠系数 |A∩B| / min(|A|,|B|)：对子集包含（错位/部分匹配）鲁棒。"""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def content_aware_filter(ref_vec: dict, tgt_vec: dict, theta: float):
    """内容感知参考滤波器（RobSelf ② 落地）：
       计算参考与目标的内容相似度；≥θ 保留权重1，<θ 软抑制（权重=sim/θ）。
       返回 (weight, sim)。不变量：抑制噪声/不匹配区域，保留有用内容。"""
    sim = cosine_dict(ref_vec, tgt_vec)
    weight = 1.0 if sim >= theta else max(sim / theta, 0.0) if theta > 0 else sim
    return weight, sim


def recall_content_filter(query: str, candidates: list, theta: float = 0.0,
                          window: int = 3) -> tuple:
    """对 recall 候选做内容感知 + 错位容忍增强（RobSelf 蒸馏落地）。

    参数：
        query     — 查询串
        candidates— recall 返回的候选 dict 列表（需含 "content"）
        theta     — 噪声抑制阈值（0=仅增强不抑制；0<θ<1=抑制 weight<θ 的候选）
        window    — 错位容忍窗口（保留接口，当前对齐用含容度吸收错位）
    返回 (过滤后候选列表, report)。
      · 每条保留候选附加 content_aware_weight / aligned_score 两字段
      · theta>0 时丢弃 content_aware_weight<θ 的噪声候选（RobSelf 去噪）
    不变量：绝不重排（保留原 jaccard score 作为主排序）；fail-open 由 caller 包裹。
    """
    q_set = set(_tokens(query))
    q_vec = _vec(query)
    kept = []
    suppressed = 0
    for r in candidates:
        content = r.get("content", "") or ""
        c_set = set(_tokens(content))
        c_vec = _vec(content)

        # ① 内容感知权重（RobSelf ②）
        if theta > 0:
            weight, _ = content_aware_filter(c_vec, q_vec, theta)
        else:
            weight = cosine_dict(c_vec, q_vec)  # 纯相似度，仅展示

        # ② 错位容忍对齐分（RobSelf ①）：吸收措辞/语序/子集包含错位
        jac = _jaccard_sets(q_set, c_set)
        cont_qc = _containment_sets(q_set, c_set)  # query 是候选的子集
        cont_cq = _containment_sets(c_set, q_set)  # 候选是 query 的子集
        aligned = max(jac, cont_qc, cont_cq)

        if theta > 0 and weight < theta:
            suppressed += 1
            continue  # 噪声候选：内容感知低相似 → 抑制（不进入召回）

        new_r = dict(r)  # 复制，避免污染原 dict
        new_r["content_aware_weight"] = round(weight, 4)
        new_r["aligned_score"] = round(aligned, 4)
        kept.append(new_r)

    rep = {"enabled": True, "theta": theta, "n_in": len(candidates),
           "n_out": len(kept), "suppressed": suppressed}
    return kept, rep


def adaptive_recall(query: str, candidates: list, load: float = 0.3,
                    k: int = 5, redundancy: int = 3) -> tuple:
    """蒸馏 #203 自适应 RAID 路由：低载冗余交叉验证 ↔ 高载分工扩容量。

    低认知负载(load<0.5)：多路冗余交叉验证——用 jaccard/content_aware/containment
        三路打分聚合取共识，抑制单边噪声，提升精度（容错、抗噪）。
    高负载(load>=0.5)：弱耦合分工——单路快排 top-k，省算力扩容量（不做交叉验证）。

    query      — 查询串
    candidates — 候选 dict 列表（需含 "content"，可选 "score"）
    load       — 当前认知负载 0~1（越高越走分工路径）
    k          — 返回条数
    redundancy — 低载时冗余路数（用于多数投票分母）
    返回 (结果列表, report)。fail-open：异常由 caller 兜底（返回原候选 top-k）。
    """
    if not candidates:
        return [], {"mode": "empty", "load": load}
    try:
        if load < 0.5:
            # ── 低载：冗余交叉验证（多路打分→共识）──
            q_set = set(_tokens(query))
            q_vec = _vec(query)
            scored = []
            for r in candidates:
                content = r.get("content", "") or ""
                c_set = set(_tokens(content))
                c_vec = _vec(content)
                jac = _jaccard_sets(q_set, c_set)
                cont = max(_containment_sets(q_set, c_set),
                           _containment_sets(c_set, q_set))
                caw = cosine_dict(c_vec, q_vec)
                votes = sum(1 for s in (jac, cont, caw) if s >= 0.1)  # 三路弱相关投票
                consensus = votes / float(redundancy) if redundancy else 0.0
                base = float(r.get("score", 0.0))
                fused = 0.6 * base + 0.4 * consensus  # 主 score 与共识加权
                new_r = dict(r)
                new_r["raid_consensus"] = round(consensus, 4)
                new_r["raid_fused"] = round(fused, 4)
                new_r["raid_votes"] = votes
                scored.append(new_r)
            scored.sort(key=lambda x: x["raid_fused"], reverse=True)
            mode = "redundant_verify"
        else:
            # ── 高载：分工扩容量（单路快排，不交叉验证）──
            scored = sorted(candidates, key=lambda x: float(x.get("score", 0.0)),
                            reverse=True)
            mode = "specialized_capacity"
        return scored[:k], {"mode": mode, "load": load,
                            "n_in": len(candidates), "n_out": min(k, len(scored))}
    except Exception:
        # fail-open：退回原样 top-k，不抛异常阻断 caller
        return sorted(candidates, key=lambda x: float(x.get("score", 0.0)),
                      reverse=True)[:k], {"mode": "fail_open", "load": load}


# ── LC_456 落地 (2026-10-30): AstrBot Memorix 混合检索 — BM25 + PageRank RRF 融合 ──
# 来源: AstrBot Memorix ★51 (exynos967/astrbot_plugin_memorix)
# BM25 稀疏路径 + PageRank 图谱拓扑二路 RRF 融合，增强 RobSelf jaccard 主排序。

_BM25_K1 = 1.5   # 词频饱和参数
_BM25_B = 0.75   # 文档长度归一化参数


def _bm25_score(query_tokens: list, doc_tokens: str, avg_dl: float,
                df_map: dict, n_docs: int) -> float:
    """单条 BM25 评分（标准公式 + IDF + 长度归一化）。

    doc_tokens — 文档内容文本（切分前）
    df_map     — {term: df} 每个词在多少文档中出现
    n_docs     — 总文档数
    avg_dl     — 平均文档 token 长度"""
    if not query_tokens or not doc_tokens:
        return 0.0
    dtoks = _tokens(doc_tokens)
    if not dtoks:
        return 0.0
    dl = len(dtoks)
    tf = Counter(dtoks)
    score = 0.0
    for qt in set(query_tokens):
        f = tf.get(qt, 0)
        if f == 0:
            continue
        df = df_map.get(qt, 0)
        idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
        num = f * (_BM25_K1 + 1.0)
        den = f + _BM25_K1 * (1.0 - _BM25_B + _BM25_B * dl / avg_dl)
        score += idf * num / den
    return score


def bm25_rerank(query: str, candidates: list) -> list:
    """BM25 稀疏召回重排（LC_456 Memorix 蒸馏落点）。

    对候选列表按 BM25 评分降序重排；不修改原列表，返回新列表。
    fail-open: 异常由 caller 兜底（返回原候选）"""
    if not candidates or not query:
        return list(candidates)
    try:
        q_toks = _tokens(query)
        contents = [c.get("content", "") or "" for c in candidates]
        dtoks_list = [_tokens(c) for c in contents]
        avg_dl = max(sum(len(t) for t in dtoks_list) / max(len(dtoks_list), 1), 1.0)
        df_map: dict[str, int] = {}
        for dt in dtoks_list:
            for term in set(dt):
                df_map[term] = df_map.get(term, 0) + 1
        n = len(candidates)
        scores = [_bm25_score(q_toks, c.get("content", ""), avg_dl, df_map, n)
                  for c in candidates]
        pairs = list(zip(candidates, scores))
        pairs.sort(key=lambda x: x[1], reverse=True)
        result = []
        for c, s in pairs:
            nc = dict(c)
            nc["bm25_score"] = round(float(s), 4)
            result.append(nc)
        return result
    except Exception:
        return list(candidates)


def build_cooccurrence_graph(evidences: list, k_hop: int = 2) -> dict:
    """从 evidence 列表抽取共现实体图谱，返回 {entity: {neighbor: weight}}。

    实体：从每个 evidence.content 抽中文词组 + 英文 token；
    共现：两个实体在同一 evidence 中出现一次 → 边权重 +1；
    k_hop 拓展：邻居的邻居按 1/k_hop 衰减计入（间接关联）。"""
    if not evidences:
        return {}
    co: dict[str, dict[str, float]] = {}
    for ev in evidences:
        content = ev.get("content", "") or ""
        ents = set(_tokens(content))
        for e in ents:
            if e not in co:
                co[e] = {}
        el = list(ents)
        for i in range(len(el)):
            for j in range(i + 1, len(el)):
                a, b = el[i], el[j]
                co.setdefault(a, {})[b] = co.get(a, {}).get(b, 0.0) + 1.0
                co.setdefault(b, {})[a] = co.get(b, {}).get(a, 0.0) + 1.0
    if k_hop <= 1:
        return co
    # k_hop 拓展（衰减间接关联）
    extended = {e: dict(nbs) for e, nbs in co.items()}
    for _ in range(k_hop - 1):
        new_ext = {e: dict(nbs) for e, nbs in extended.items()}
        for e, nbs in extended.items():
            for nb, w in nbs.items():
                for nn, w2 in co.get(nb, {}).items():
                    if nn == e:
                        continue
                    decay = w2 / k_hop
                    new_ext.setdefault(e, {})[nn] = new_ext.get(e, {}).get(nn, 0.0) + decay
        extended = new_ext
    return extended


def pagerank_rerank(candidates: list, graph: dict, damping: float = 0.85,
                    iterations: int = 20) -> list:
    """PageRank 图谱拓扑重排（LC_456 Memorix 蒸馏落点）。

    graph 来自 build_cooccurrence_graph；对每条候选 token 求 PR 值之和作为最终分。
    fail-open: 异常由 caller 兜底（返回原候选）。"""
    if not candidates or not graph:
        return list(candidates)
    try:
        nodes = list(graph.keys())
        n = len(nodes)
        if n == 0:
            return list(candidates)
        pr = {e: 1.0 / n for e in nodes}
        for _ in range(iterations):
            new_pr = {}
            for e in nodes:
                rank_sum = 0.0
                for nb, w in graph.get(e, {}).items():
                    nb_deg = sum(graph.get(nb, {}).values()) or 1.0
                    rank_sum += pr.get(nb, 0.0) * w / nb_deg
                new_pr[e] = (1.0 - damping) / n + damping * rank_sum
            pr = new_pr
        result = []
        for c in candidates:
            content = c.get("content", "") or ""
            toks = set(_tokens(content))
            score = sum(pr.get(t, 0.0) for t in toks) / max(len(toks), 1)
            nc = dict(c)
            nc["pagerank_score"] = round(float(score), 6)
            result.append(nc)
        return result
    except Exception:
        return list(candidates)


def rrf_fuse(lists_and_weights: list, k: int = 60) -> list:
    """RRF (Reciprocal Rank Fusion) 融合多路排序结果。

    lists_and_weights — [(list, weight), ...]; list 是 bm25/pagerank/jaccard 任一输出
    返回融合后 top-k 候选（按 RRF 分降序）。"""
    if not lists_and_weights:
        return []
    scores: dict[str, float] = {}
    id_map: dict[str, dict] = {}
    for lst, w in lists_and_weights:
        for rank, item in enumerate(lst):
            iid = item.get("id", item.get("anchor_id", str(id(item))))
            scores[iid] = scores.get(iid, 0.0) + w / (k + rank + 1)
            id_map[iid] = item
    sorted_ids = sorted(scores.keys(), key=lambda x: scores[x], reverse=True)
    return [id_map[i] for i in sorted_ids]


def hybrid_recall_pipeline(query: str, candidates: list,
                          scope_filter: str | None = None,
                          k: int = 10) -> tuple:
    """LC_456 混合召回管线：scope 过滤 → BM25 稀疏召回 → PageRank 图谱重排 → RRF 融合。

    query         — 查询串
    candidates    — RobSelf/jaccard 主召回结果（需含 content/id）
    scope_filter  — None=不过滤；指定 scope="session" 则只留该 scope 的 evidence
    k             — 返回条数
    返回 (结果列表, report)。fail-open: 异常由 caller 兜底（返回原候选 top-k）"""
    if not candidates:
        return [], {"mode": "empty"}
    try:
        # ① scope 过滤（privacy boundary, memory_beyond model）
        if scope_filter:
            candidates = [c for c in candidates
                          if c.get("scope", "session") == scope_filter
                          or c.get("scope", "session") in ("shared", "global")]
        # ①b 确定性两轮证据扩展：保留首轮正分种子，桥接词只召回未见候选。
        first_round = [c for c in candidates if float(c.get("score", 0.0)) > 0.0]
        if not first_round:
            first_round = candidates[:1]
        candidates, expansion_report = expand_multihop_evidence(
            query, first_round, corpus=candidates,
            seed_k=5, term_limit=10, candidate_k=10,
        )
        # ② BM25 稀疏路径重排
        bm25_ranked = bm25_rerank(query, candidates)
        # ③ PageRank 图谱重排（基于全量 evidence 的共现图）
        graph = build_cooccurrence_graph(candidates)
        pr_ranked = pagerank_rerank(bm25_ranked, graph)
        # ④ RRF 融合 BM25 + PageRank + input(jaccard) 三路
        fused = rrf_fuse([(bm25_ranked, 1.0), (pr_ranked, 1.0),
                          (candidates, 0.8)])
        kept = fused[:k] if k else fused
        report = {"mode": "hybrid", "n_in": len(candidates), "n_out": len(kept),
                  "scope_filter": scope_filter,
                  "multihop_expanded_count": expansion_report["expanded_count"],
                  "multihop_terms": expansion_report["expansion_terms"]}
        return kept, report
    except Exception:
        return candidates[:k], {"mode": "fail_open"}

