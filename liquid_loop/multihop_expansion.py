"""确定性两轮证据扩展：本地规则结构，不含远程检索与神经模型。

## 输入 / 输出槽位
- 输入：首轮种子证据；输出：第二轮未见候选与去重后的证据集合。

## 现行判定条件
- 首轮种子证据保留；从种子段落抽取有界桥接词；第二轮只召回未见候选；按稳定 ID / 内容指纹去重；跳数、种子数、桥接词数、候选数均有上限。
- 不含远程 JEV、网络调用、嵌入模型、神经重排器、SQLite C 扩展或 Rust 运行栈。

## 历史与边界依据
- SAG2 可借鉴子集，2026-12-13；仅落地液环本地边界内规则。
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from typing import Any

_TOKEN = re.compile(r"[一-鿿]+|[a-zA-Z0-9]+")
_STOP_EN = {
    "the", "and", "for", "with", "that", "this", "from", "into", "after",
    "before", "between", "without", "within", "using", "used", "also",
}


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text or "")


def _bridge_tokens(text: str) -> list[str]:
    """抽取桥接词：英文取长度 ≥3 词，中文取相邻双字，避免单字噪声扩散。"""
    tokens: list[str] = []
    for token in _tokens(text):
        if re.fullmatch(r"[一-鿿]+", token):
            run = token
            if len(run) >= 2:
                tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
        elif len(token) >= 3 and token.lower() not in _STOP_EN:
            tokens.append(token.lower())
    return tokens


def _candidate_id(item: dict[str, Any]) -> str:
    for key in ("id", "memory_id", "anchor_id"):
        value = item.get(key)
        if value:
            return str(value)
    digest = hashlib.sha1(str(item.get("content", "")).encode("utf-8")).hexdigest()[:12]
    return f"fp:{digest}"


def _bridge_terms(
    query_tokens: set[str],
    seeds: list[dict[str, Any]],
    corpus: list[dict[str, Any]],
    term_limit: int,
) -> tuple[list[str], dict[str, float]]:
    seed_tf: Counter[str] = Counter()
    for seed in seeds:
        for token in _bridge_tokens(str(seed.get("content", ""))):
            if token not in query_tokens:
                seed_tf[token] += 1

    if not seed_tf:
        return [], {}

    doc_freq: Counter[str] = Counter()
    for item in corpus:
        for token in set(_bridge_tokens(str(item.get("content", "")))):
            doc_freq[token] += 1

    n_docs = max(1, len(corpus))
    scores: dict[str, float] = {}
    for token, frequency in seed_tf.items():
        rarity = math.log((n_docs + 1.0) / (doc_freq.get(token, 0) + 1.0))
        scores[token] = frequency * rarity

    ordered = sorted(
        scores,
        key=lambda token: (-scores[token], token),
    )[: max(0, term_limit)]
    return ordered, {token: round(scores[token], 6) for token in ordered}


def expand_multihop_evidence(
    query: str,
    seeds: list[dict[str, Any]],
    corpus: list[dict[str, Any]] | None = None,
    *,
    seed_k: int = 5,
    term_limit: int = 10,
    candidate_k: int = 10,
    hop_limit: int = 1,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """保留首轮种子，并用有界桥接词召回第二轮未见候选。

    参数：
        query: 原始查询。
        seeds: 首轮候选 dict 列表，需含 `id`/`memory_id` 或可回退内容指纹。
        corpus: 可供二轮检索的候选；缺省使用 seeds。
        seed_k: 参与桥接词抽取的种子上限。
        term_limit: 桥接词数量上限。
        candidate_k: 二轮新增候选上限。
        hop_limit: 保留给调用方声明的跳数预算；本实现只执行一轮二轮扩展。

    返回：(候选列表, 报告 dict)。候选为浅拷贝，不修改入参 dict。
    """
    corpus = list(corpus if corpus is not None else seeds)
    if not seeds:
        return [], {"mode": "multihop", "n_in": 0, "n_out": 0, "seen_count": 0,
                    "expanded_count": 0, "seed_count": 0, "hops": 0,
                    "expansion_terms": []}

    seed_cap = max(1, seed_k)
    term_cap = max(0, term_limit)
    candidate_cap = max(1, candidate_k)
    hops = 1 if max(1, hop_limit) >= 1 else 0

    query_tokens = set(_bridge_tokens(query))
    ranked_seeds = sorted(
        seeds,
        key=lambda item: (-float(item.get("score", 0.0)), _candidate_id(item)),
    )[:seed_cap]

    terms, term_scores = _bridge_terms(query_tokens, ranked_seeds, corpus, term_cap)
    seen: set[str] = set()
    output: list[dict[str, Any]] = []

    for seed in ranked_seeds:
        item = dict(seed)
        cid = _candidate_id(item)
        if cid in seen:
            continue
        seen.add(cid)
        item["multihop_seed"] = True
        item["multihop_expanded"] = False
        item["expansion_terms"] = []
        output.append(item)

    expansions: list[dict[str, Any]] = []
    expansion_terms = set(terms)
    for item in corpus:
        cid = _candidate_id(item)
        if cid in seen:
            continue
        content_tokens = set(_bridge_tokens(str(item.get("content", ""))))
        shared = sorted(expansion_terms & content_tokens)
        if not shared:
            continue
        bridge_score = sum(term_scores.get(token, 0.0) for token in shared)
        if bridge_score <= 0.0:
            continue
        copy = dict(item)
        copy["multihop_seed"] = False
        copy["multihop_expanded"] = True
        copy["expansion_terms"] = shared
        copy["bridge_score"] = round(bridge_score, 6)
        expansions.append(copy)

    expansions.sort(
        key=lambda item: (-float(item.get("bridge_score", 0.0)),
                          -float(item.get("score", 0.0)), _candidate_id(item))
    )
    output.extend(expansions[:candidate_cap])

    report = {
        "mode": "multihop",
        "n_in": len(seeds),
        "n_out": len(output),
        "seen_count": len(seen),
        "expanded_count": min(len(expansions), candidate_cap),
        "seed_count": len(output) - min(len(expansions), candidate_cap),
        "hops": hops,
        "expansion_terms": terms,
    }
    return output, report
