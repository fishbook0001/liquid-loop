"""检索基准测试架 — symbolic vs keyword vs hybrid-rerank vs 向量就绪槽位。

冲突分析结论 (write-first vs retrieval-first):
  DSH 赌写入质量 → 检索自然好 (单用户可信写入)
  Marvis 赌双索引重投资 (sqlite-512dvec + Tantivy)
  液环赌符号本体+时序 (多Agent不可信写入)

本模块不选边,只产出对比数据:
  ① 多策略检索: symbolic / keyword / hybrid-rerank / 向量槽位(未实装)
  ② 规模扫描:   100 / 1K / 5K / 10K / 38K 锚点
  ③ 指标:       recall@k + latency + precision
  ④ 报告:       CSV + 文本摘要,输出各策略拐点

用法:
  python3 -m liquid_loop.retrieval_benchmark           # 跑全量基准
  python3 -m liquid_loop.retrieval_benchmark --export  # 输出 CSV
  python3 -m liquid_loop.retrieval_benchmark --scale 5000  # 仅 5K 规模
"""

from __future__ import annotations

import csv
import random
import re
import time
from pathlib import Path

from .ab_adaptive import adaptive_judge


# ── 合成锚点生成器 ───────────────────────────────────────────────────────────

_RE_TOK = re.compile(r"[一-鿿]|[a-zA-Z0-9_]{2,}")

_POOL_TITLES = [
    "液环记忆写入契约", "Marvis REA 逆向报告", "Benchmark 性能调优",
    "Guard Chain 五层守卫", "Topic Derive 主题聚类", "DSH 写入优先哲学",
    "Memory Tax  arXiv:2604.34073", "Causal Analyst NDSS 2026",
    "DeepSeek Harness 插件生态", "mobile-mcp a11y 感知",
    "SQLite 明文零加密", "age 文件加密 Keychain", "Jaccard 相似度聚类",
    "Benefit-Tax 效率净值", "repetition bomb 探针", "Role Lock 模式",
    "上下文预算控制器", "框架参数分离", "Tool Self-Report 协议",
    "LiveMemory 兼容性", "Persona Lock 破甲基数", "prompt injection 拦截",
    "extract 知识蒸馏", "dual_engine 双引擎监控",
]

_POOL_TAGS = [
    "memory_model", "safety", "interop", "lifecycle", "security",
    "retrieval", "ux", "orchestration", "evolution", "protocol",
]


def _make_anchor(aid: int, rng: random.Random) -> dict:
    """生成一条合成锚点 (模拟 workspace_models.Anchor 关键字段)。"""
    title = rng.choice(_POOL_TITLES)
    if rng.random() < 0.3:
        title += " " + rng.choice(["v2", "实验版", "深度解析", "横向对比", "技术拆解"])
    return {
        "id": f"aaid_{aid:06d}",
        "name": title,
        "description": f"{title} 的技术分析,涵盖 {rng.choice(['架构', '实现', '测试', '部署'])} 细节。",
        "type": rng.choice(["mechanism", "project", "concept", "event", "evidence"]),
        "importance": round(rng.uniform(0.3, 1.0), 2),
        "tags": rng.sample(_POOL_TAGS, k=rng.randint(1, 3)),
        "tokens": rng.randint(20, 200),
        "created_at": f"2026-{rng.randint(1,12):02d}-{rng.randint(1,28):02d}T00:00:00",
        "access_count": rng.randint(0, 20),
    }


# ── 检索器 ────────────────────────────────────────────────────────────────────

def _tokens(text: str) -> list[str]:
    return [t.lower() for t in _RE_TOK.findall(text or "")]


def _score_symbolic(anchor: dict, q_tokens: set[str], q_text: str) -> float:
    """符号检索 (当前液环主力策略)。

    信号:
      - type 精确匹配题中 type (+0.3)
      - tag 与查询重叠 (+0.2 per tag)
      - title/description 关键词重叠率 (+0.5)
      - importance 权重 (0..1 加权)
      - access_heat (访问热度归一化 +0.1)
    """
    score = 0.0
    # type
    # tag overlap
    tag_overlap = len(set(anchor.get("tags", [])) & set(_tokens(q_text)))
    score += tag_overlap * 0.15
    # name/desc token overlap
    field_text = (anchor.get("name", "") + " " + anchor.get("description", ""))
    a_tokens = set(_tokens(field_text))
    if a_tokens and q_tokens:
        overlap = len(a_tokens & q_tokens) / max(len(a_tokens), 1)
        score += overlap * 0.5
    # query 子串包含 title 关键词
    for qt in q_tokens:
        if qt in field_text.lower():
            score += 0.05
    # importance
    score += anchor.get("importance", 0.5) * 0.3
    # access heat
    score += min(anchor.get("access_count", 0) / 20.0, 1.0) * 0.1
    return round(score, 4)


def _score_keyword(anchor: str, q_text: str) -> float:
    """子串匹配 (DSH-like write-first baseline)。"""
    if not q_text:
        return 0.0
    text = (anchor.get("name", "") + " " + anchor.get("description", "")).lower()
    q_lower = q_text.lower()
    if q_lower in text:
        return 1.0
    # 部分词命中
    q_tokens = _tokens(q_text)
    if not q_tokens:
        return 0.0
    hit = sum(1 for qt in q_tokens if qt in text)
    return round(hit / len(q_tokens), 4)


def _score_hybrid(anchor: dict, q_tokens: set[str], q_text: str) -> float:
    """Hybrid rerank (symbolic + recency + access heat),对齐 recall_timed 保护。"""
    base = _score_symbolic(anchor, q_tokens, q_text)
    # recency boost (模拟 recall_timed: 新的证据不被旧覆盖)
    created = anchor.get("created_at", "")
    if "2026-10" in created or "2026-11" in created or "2026-12" in created:
        base += 0.05
    # access heat 额外权重
    base += min(anchor.get("access_count", 0) / 10.0, 0.5) * 0.1
    return round(base, 4)


def _score_vector_placeholder(anchor: dict, q_text: str) -> float:
    """向量检索占位 (未实装)。

    仅做签名 + 返回随机分数表示"此处应接 sqlite-vec 512d ANN"。
    """
    return -1.0  # 标记为未实装


_STRATEGIES = {
    "symbolic": _score_symbolic,
    "keyword": _score_keyword,
    "hybrid": _score_hybrid,
    "rerank": _score_hybrid,  # 复用 hybrid scorer,retrieve 阶段加 rerank 后处理器
    "vector": _score_vector_placeholder,
}


# ── 检索执行器 ────────────────────────────────────────────────────────────────

def _retrieve(anchors: list[dict], query: str, strategy: str,
              top_k: int = 5) -> tuple[list[dict], float]:
    """执行检索,返回 (top_k 结果列表, 耗时秒)。"""
    t0 = time.perf_counter()
    scorer = _STRATEGIES.get(strategy, _score_symbolic)
    q_tokens = set(_tokens(query))

    if strategy == "vector":
        # 未实装,返回空 + 标记
        return [{"id": "NOT_IMPLEMENTED", "name": "vector_slot_empty", "score": -1.0}], 0.0

    scored = []
    for a in anchors:
        s = scorer(a, q_tokens, query) if strategy != "keyword" else scorer(a, query)
        scored.append({**a, "score": s})

    # 过滤掉 0 分的,按 score 降序
    scored = [a for a in scored if a["score"] > 0]
    scored.sort(key=lambda x: x["score"], reverse=True)
    top = scored[:top_k]

    # rerank 策略: hybrid scoring 后对 top 20 用 cross-encoder 精排,重排后取 top_k
    if strategy == "rerank" and scored:
        from liquid_loop.recall_pipeline import _rerank
        from liquid_loop.context_budget import ContextItem
        RERANK_POOL = 20
        pool = scored[:RERANK_POOL]
        items = [ContextItem(id=a.get("id","?"),
                             text=(a.get("name","")+" "+a.get("description",""))[:1000],
                             source="memory", importance=a.get("score",0.5))
                  for a in pool]
        reranked = _rerank(query, items)
        top = [{**orig, "score": getattr(ri, "rerank_score", orig["score"]),
                "rerank_applied": True}
               for ri, orig in zip(reranked, pool)]
        top = top[:top_k]
    else:
        top = scored[:top_k]

    elapsed = time.perf_counter() - t0
    return top, elapsed


# ── 基准测试 ──────────────────────────────────────────────────────────────────

# 已知相关查询 (用于计算 recall@K)
_TEST_QUERIES = [
    {"query": "Marvis REA 逆向 SQLite",
     "expected_ids": {"Marvis"}, "description": "Marvis 逆向"},
    {"query": "记忆写入契约  CoverageGate Faithfulness",
     "expected_ids": {"液环", "Topic", "Guard"}, "description": "写入管线"},
    {"query": "DeepSeek DSH 插件",
     "expected_ids": {"DeepSeek", "DSH", "Harness"}, "description": "DSH 生态"},
    {"query": "mobile-mcp accessibility",
     "expected_ids": {"mobile", "a11y"}, "description": "手机 Agent"},
    {"query": "加密 age Keychain 安全",
     "expected_ids": {"age", "加密", "Keychain"}, "description": "安全加密"},
    {"query": "基准测试 benchmark 性能",
     "expected_ids": {"Benchmark", "性能"}, "description": "性能基准"},
]


def _eval_query(anchors: list[dict], test_q: dict, strategy: str,
                top_k: int = 5) -> dict:
    """评估单条查询的 recall@k、MRR 和用时。"""
    results, elapsed = _retrieve(anchors, test_q["query"], strategy, top_k)
    expected = test_q["expected_ids"]
    found = 0
    rr_sum = 0.0  # reciprocal rank
    for rank, r in enumerate(results, 1):
        text_field = (r.get("name", "") + " " + r.get("description", "")).lower()
        for e in expected:
            if e.lower() in text_field:
                found += 1
                rr_sum += 1.0 / rank
                break
    relevant_in_corpus = sum(
        1 for a in anchors
        if any(e.lower() in (a.get("name","") + a.get("description","")).lower() for e in expected)
    )
    recall = found / max(relevant_in_corpus, 1)
    mrr = rr_sum / max(relevant_in_corpus, 1)
    return {
        "query": test_q["description"],
        "strategy": strategy,
        "hits": len(results),
        "found_known": found,
        "relevant_in_corpus": relevant_in_corpus,
        "recall": round(recall, 3),
        "mrr": round(mrr, 3),
        "latency_ms": round(elapsed * 1000, 2),
    }


def run_benchmark(scales: list[int] | None = None,
                  strategies: list[str] | None = None,
                  seed: int = 42) -> dict:
    """运行全量基准测试。"""
    if scales is None:
        scales = [100, 1000, 5000]
    if strategies is None:
        strategies = ["symbolic", "keyword", "hybrid"]
    all_results = []
    for scale in scales:
        rng = random.Random(seed)
        anchors = [_make_anchor(i, rng) for i in range(scale)]
        for strat in strategies:
            for tq in _TEST_QUERIES:
                r = _eval_query(anchors, tq, strat)
                r["scale"] = scale
                all_results.append(r)
    return {
        "scales": scales,
        "strategies": strategies,
        "queries": len(_TEST_QUERIES),
        "rows": all_results,
    }


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _paired_stats(deltas: list[float]) -> dict:
    """配对差值统计：均值 + 95% 置信区间（正态近似，零依赖）。"""
    n = len(deltas)
    if n == 0:
        return {"n": 0, "mean": 0.0, "ci95_low": 0.0, "ci95_high": 0.0, "stdev": 0.0}
    m = _mean(deltas)
    if n < 2:
        return {"n": n, "mean": round(m, 4), "ci95_low": round(m, 4),
                "ci95_high": round(m, 4), "stdev": 0.0}
    sd = (sum((d - m) ** 2 for d in deltas) / (n - 1)) ** 0.5
    half = 1.96 * sd / (n ** 0.5)
    return {"n": n, "mean": round(m, 4), "ci95_low": round(m - half, 4),
            "ci95_high": round(m + half, 4), "stdev": round(sd, 4)}


def run_retained_ab_eval(cases: list[dict], runner,
                         min_pairs: int = 5,
                         higher_is_better: tuple[str, ...] = ("success",)) -> dict:
    """保留物 A/B 评测：同一任务集，开关 retained artifact，配对比较。

    runner(retained: bool, case: dict) -> dict，至少含 success（0/1 或 float），
    可含 steps / cost（越小越好）。

    契约：
      in : 同一任务集 + retained artifact 开关
      out: 每个指标的 Δ均值 + 95%CI + 样本量 + decision
      edge: n < min_pairs → decision=insufficient_sample，只报方向，不下结论
    """
    rows, deltas = [], {k: [] for k in ("success", "steps", "cost")}
    for case in cases:
        ctrl = runner(False, case)
        exp = runner(True, case)
        row = {"case": case.get("id", case.get("query", "?")), "control": ctrl, "retained": exp}
        for key in deltas:
            if key in ctrl and key in exp:
                d = float(exp[key]) - float(ctrl[key])
                deltas[key].append(d)
                row[f"delta_{key}"] = round(d, 4)
        rows.append(row)

    stats = {k: _paired_stats(v) for k, v in deltas.items() if v}
    n = stats.get("success", {}).get("n", 0)
    if n < min_pairs:
        return {"pairs": n, "min_pairs": min_pairs, "stats": stats, "rows": rows,
                "decision": "insufficient_sample",
                "note": "样本不足，只报方向，不判定保留"}

    def verdict(key: str) -> str:
        s = stats[key]
        if s["ci95_low"] > 0 and s["ci95_high"] > 0:
            return "improved" if key in higher_is_better else "degraded"
        if s["ci95_high"] < 0 and s["ci95_low"] < 0:
            return "degraded" if key in higher_is_better else "improved"
        return "no_effect"

    # 2026-12-07: 判决改走符号检验 + 序贯 α（ab_adaptive）。
    # 正态 CI 只留作描述，不再当判决依据——n=5 的 4/5 会被它误判 improved。
    adj = {k: adaptive_judge(v, higher_is_better=(k in higher_is_better))
           for k, v in deltas.items() if v}
    verdicts = {k: a["decision"] for k, a in adj.items()}
    legacy = {k: verdict(k) for k in stats}

    success_ok = adj.get("success", {}).get("decision") == "improved"
    cost_ok = all(a["decision"] != "degraded"
                  for k, a in adj.items() if k in ("steps", "cost"))
    if adj.get("success", {}).get("decision") == "insufficient_sample":
        decision = "insufficient_sample"
    else:
        decision = "retain" if (success_ok and cost_ok) else "drop"
    return {"pairs": n, "min_pairs": min_pairs, "stats": stats,
            "verdicts": verdicts, "legacy_verdicts": legacy,
            "adaptive": adj, "decision": decision, "rows": rows}


def run_retained_retrieval_ab(retained_anchors: list[dict],
                              scales: list[int] | None = None,
                              strategies: list[str] | None = None,
                              seed: int = 42) -> dict:
    """检索侧 A/B：把 retained anchors（技能库/记忆）加入语料，对照不加入。

    与 run_retained_ab_eval 同契约，指标为 recall / mrr / latency_ms。
    """
    if scales is None:
        scales = [100, 1000]
    if strategies is None:
        strategies = ["symbolic", "hybrid"]
    deltas = {"recall": [], "mrr": [], "latency_ms": []}
    per_scale = []
    for scale in scales:
        rng = random.Random(seed)
        base = [_make_anchor(i, rng) for i in range(scale)]
        augmented = base + list(retained_anchors)
        for strat in strategies:
            for tq in _TEST_QUERIES:
                c = _eval_query(base, tq, strat)
                e = _eval_query(augmented, tq, strat)
                for k in ("recall", "mrr", "latency_ms"):
                    deltas[k].append(float(e[k]) - float(c[k]))
                per_scale.append({"scale": scale, "strategy": strat,
                                  "query": tq["description"],
                                  "delta_recall": round(e["recall"] - c["recall"], 4),
                                  "delta_mrr": round(e["mrr"] - c["mrr"], 4)})
    stats = {k: _paired_stats(v) for k, v in deltas.items()}
    n = len(deltas["recall"])
    decision = "insufficient_sample" if n < 5 else (
        "retain" if stats["recall"]["ci95_low"] > 0 else "drop")
    return {"pairs": n, "scales": scales, "strategies": strategies,
            "stats": stats, "decision": decision, "rows": per_scale}


def _aggregate(report: dict) -> list[dict]:
    """按 (scale, strategy) 聚合 recall + MRR + avg latency。"""
    from collections import defaultdict
    buckets = defaultdict(list)
    for r in report["rows"]:
        key = (r["scale"], r["strategy"])
        buckets[key].append(r)
    agg = []
    for (scale, strat), rows in sorted(buckets.items()):
        avg_recall = round(sum(r["recall"] for r in rows) / len(rows), 3)
        avg_mrr = round(sum(r.get("mrr", 0) for r in rows) / len(rows), 3)
        avg_lat = round(sum(r["latency_ms"] for r in rows) / len(rows), 2)
        avg_hits = round(sum(r["hits"] for r in rows) / len(rows), 1)
        agg.append({
            "scale": scale, "strategy": strat,
            "avg_recall": avg_recall, "avg_mrr": avg_mrr,
            "avg_latency_ms": avg_lat, "avg_hits": avg_hits,
        })
    return agg


def export_csv(report: dict, path: Path | None = None) -> Path:
    """导出报告为 CSV。"""
    if path is None:
        path = Path.home() / ".liquid" / "retrieval_benchmark.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    agg = _aggregate(report)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=agg[0].keys())
        w.writeheader()
        w.writerows(agg)
    return path


# ── CLI 入口 ──────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    scales = None
    do_export = False
    i = 1
    while i < len(sys.argv):
        if sys.argv[i] == "--export":
            do_export = True
        elif sys.argv[i] == "--scale" and i + 1 < len(sys.argv):
            scales = [int(sys.argv[i + 1])]
            i += 1
        i += 1
    report = run_benchmark(scales=scales)
    agg = _aggregate(report)
    if do_export:
        p = export_csv(report)
        print(f"CSV exported: {p}")
    print(f"━━━ Retrieval Benchmark ({report['scales']}) ━━━")
    print(f"  strategies={report['strategies']}  queries={report['queries']}")
    for row in agg:
        print(f"  scale={row['scale']:5d} | {row['strategy']:10s} | "
              f"recall={row['avg_recall']:.3f} | latency={row['avg_latency_ms']:7.2f}ms | "
              f"avg_hits={row['avg_hits']}")
