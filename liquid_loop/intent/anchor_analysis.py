"""离线意图锚点、高频词、因果耦合与匹配分析（只读统计，不进生产路径）。

## 输入 / 输出槽位
- 输入：语料条目序列（文本、锚点、标签等字段，按调用方映射）。
- 输出：锚点 / 高频词 / 耦合 / 相似度的统计结果与可复核证据展开。

## 现行判定条件
- 判据沿用零依赖字面路径：字符 bigram / 英文数字 token + 原型 Dice 相似度。
- 本模块不参与生产分类、授权、出价或记忆写入；离线产物仅供人工复核与阈值参考。

## 历史与边界依据
- 离线分析工具，判据与 matcher 字面相似度路径同源；不参与生产分类、授权或记忆写入。
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from itertools import combinations
from typing import Any, Iterable, Mapping

from . import lexicon, userintent
from .matcher import similarity
from .perception import perceive

_URL_RE = re.compile(r"https?://\S+|v\.douyin\.com/\S+", re.IGNORECASE)
_EN_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_.\-]*")
_CN_RUN_RE = re.compile(r"[一-鿿]+")
_STOP_TOKENS = lexicon.FUNC | lexicon.NORM | lexicon.INCREMENT | lexicon.DEIXIS | lexicon.QUESTION

CONTEXT_DEPENDENT_LABELS: dict[str, tuple[str, ...]] = {
    "continue": ("继续", "接着", "往下", "下一步", "再来", "照旧", "同上"),
    "confirm": ("好", "好的", "接受", "批准", "确认", "同意"),
    "expand": ("补充", "另外", "追加", "拓宽", "再加", "再补", "加一条"),
}


def tokenize_text(text: str) -> list[str]:
    """提取可复核 token：英文/数字标识与中文连续串 bigram；URL 和虚词剔除。"""
    raw = _URL_RE.sub(" ", (text or "").lower())
    tokens: set[str] = set()

    for token in _EN_TOKEN_RE.findall(raw):
        token = token.strip("._-")
        if len(token) >= 2 and token not in _STOP_TOKENS:
            tokens.add(token)

    for run in _CN_RUN_RE.findall(raw):
        for index in range(len(run) - 1):
            bigram = run[index:index + 2]
            if bigram not in _STOP_TOKENS and all(char not in lexicon.FUNC for char in bigram):
                tokens.add(bigram)

    return sorted(tokens)


def _normalize_rows(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for row in rows:
        text = str(row.get("text", "")).strip()
        label = str(row.get("label", "")).strip()
        if not text or not label:
            continue
        item = dict(row)
        item["text"] = text
        item["label"] = label
        item["_index"] = len(normalized)
        normalized.append(item)
    return normalized


def _ambiguity(probs: Mapping[str, float]) -> dict[str, float]:
    values = sorted((float(v) for k, v in probs.items() if not k.startswith("_")), reverse=True)
    if not values:
        return {"top1": 0.0, "top2": 0.0, "margin": 0.0, "entropy": 0.0}
    top1 = values[0]
    top2 = values[1] if len(values) > 1 else 0.0
    if len(values) <= 1:
        entropy = 0.0
    else:
        entropy = -sum(p * math.log(p) for p in values if p > 0) / math.log(len(values))
    return {"top1": top1, "top2": top2, "margin": top1 - top2, "entropy": entropy}


def _label_value(value: Any) -> str:
    return getattr(value, "value", str(value))


def _signal_dict(signals: Any) -> dict[str, Any]:
    return {
        "norms": sorted(signals.norms),
        "increments": sorted(signals.increments),
        "deixis": sorted(signals.deixis),
        "strong": sorted(signals.strong),
        "numbers": sorted(signals.numbers),
        "is_question": signals.is_question,
        "is_imperative": signals.is_imperative,
        "has_rule_shape": signals.has_rule_shape,
    }


def _nearest_exemplar(text: str) -> dict[str, Any]:
    best_score = -1.0
    best_label = ""
    best_exemplar = ""
    for intent, exemplars in userintent.EXEMPLARS.items():
        for exemplar in exemplars:
            score = similarity(text, exemplar)
            if score > best_score:
                best_score, best_label, best_exemplar = score, intent.value, exemplar
    return {"nearest_label": best_label, "nearest_exemplar": best_exemplar, "nearest_score": round(best_score, 4)}


def match_row(
    row: Mapping[str, Any],
    policy_snapshot: Mapping[str, Mapping[str, Any]] | None = None,
    policy_resolver: Any = None,
) -> dict[str, Any]:
    """对单条标注样本运行现有字面分类器，并展开策略、证据与耦合备注。"""
    item = dict(row)
    text = item["text"]
    truth = item["label"]
    base_policy = dict((policy_snapshot or {}).get(truth, {}))
    policy = policy_resolver(item, base_policy) if policy_resolver else base_policy

    probs = {_label_value(key): float(value) for key, value in userintent.classify(text).items()}
    predicted = max(probs, key=lambda key: probs[key]) if probs else ""
    nearest = _nearest_exemplar(text)
    tokens = tokenize_text(text)
    signals = perceive(text)
    ambiguity = _ambiguity(probs)

    coupling_notes: list[str] = []
    if truth in CONTEXT_DEPENDENT_LABELS:
        phrases = "、".join(CONTEXT_DEPENDENT_LABELS[truth])
        coupling_notes.append(f"上下文依赖：需 pending 开放任务承接；承接短语：{phrases}")
    if str(item.get("context_required", False)).lower() in {"true", "1", "yes"}:
        coupling_notes.append("样本口径标注为需要上下文，单句分类不能替代对话状态判定")

    causal_chain = [
        {"stage": "input", "text": text, "label": truth, "scenario": item.get("scenario", "")},
        {"stage": "perception", "signals": _signal_dict(signals)},
        {"stage": "anchor", "tokens": tokens, "evidence_tokens": tokens},
        {
            "stage": "classification",
            "predicted_label": predicted,
            "confidence": round(float(probs.get(predicted, 0.0)), 4) if probs else 0.0,
            "ambiguity": ambiguity,
            **nearest,
        },
        {"stage": "policy", "policy": policy, "route_mode": policy.get("route_mode", "")},
    ]

    return {
        "text": text,
        "truth_label": truth,
        "predicted_label": predicted,
        "correct": predicted == truth,
        "confidence": round(float(probs.get(predicted, 0.0)), 4) if probs else 0.0,
        "probs": {key: round(value, 4) for key, value in probs.items()},
        "nearest_label": nearest["nearest_label"],
        "nearest_exemplar": nearest["nearest_exemplar"],
        "nearest_score": nearest["nearest_score"],
        "tokens": tokens,
        "signals": _signal_dict(signals),
        "policy": policy,
        "scenario": item.get("scenario", ""),
        "context_required": bool(item.get("context_required", False)),
        "coupling_notes": coupling_notes,
        "causal_chain": causal_chain,
    }


def analyze_corpus(
    rows: Iterable[Mapping[str, Any]],
    policy_snapshot: Mapping[str, Mapping[str, Any]] | None = None,
    top_anchors: int = 10,
    policy_resolver: Any = None,
) -> dict[str, Any]:
    """汇总标签高频锚点、标签间耦合、策略路径与逐条匹配结果。"""
    corpus = _normalize_rows(rows)
    label_counts = Counter(item["label"] for item in corpus)
    token_labels: dict[str, dict[str, set[int]]] = defaultdict(lambda: defaultdict(set))
    label_tokens: dict[str, set[str]] = defaultdict(set)

    for item in corpus:
        tokens = tokenize_text(item["text"])
        item["_tokens"] = tokens
        label_tokens[item["label"]].update(tokens)
        for token in tokens:
            token_labels[token][item["label"]].add(item["_index"])

    anchors: dict[str, list[dict[str, Any]]] = {}
    for label, label_rows in label_counts.items():
        items: list[dict[str, Any]] = []
        for token, by_label in token_labels.items():
            row_indexes = by_label.get(label, set())
            if not row_indexes:
                continue
            label_share = len(row_indexes) / label_rows
            global_share = len({idx for indexes in by_label.values() for idx in indexes}) / len(corpus)
            lift = label_share / global_share if global_share > 0 else 0.0
            kind = "strong" if _EN_TOKEN_RE.fullmatch(token) else "bigram"
            items.append({
                "token": token,
                "kind": kind,
                "row_count": len(row_indexes),
                "label_share": round(label_share, 4),
                "global_share": round(global_share, 4),
                "lift": round(lift, 4),
                "score": round(len(row_indexes) * lift, 4),
                "evidence": [corpus[idx]["text"] for idx in sorted(row_indexes)],
            })
        items.sort(key=lambda item: (-item["score"], item["token"]))
        anchors[label] = items[:top_anchors]

    token_table: list[dict[str, Any]] = []
    for token, by_label in sorted(token_labels.items(), key=lambda pair: (-len({idx for indexes in pair[1].values() for idx in indexes}), pair[0])):
        token_table.append({
            "token": token,
            "document_frequency": len({idx for indexes in by_label.values() for idx in indexes}),
            "label_distribution": {label: len(indexes) for label, indexes in sorted(by_label.items())},
        })

    label_pairs: list[dict[str, Any]] = []
    for label_a, label_b in combinations(sorted(label_counts), 2):
        shared = sorted(label_tokens[label_a] & label_tokens[label_b])
        if not shared:
            continue
        union = label_tokens[label_a] | label_tokens[label_b]
        label_pairs.append({
            "label_a": label_a,
            "label_b": label_b,
            "shared_tokens": shared,
            "shared_count": len(shared),
            "token_jaccard": round(len(shared) / len(union), 4) if union else 0.0,
        })
    label_pairs.sort(key=lambda edge: (-edge["shared_count"], -edge["token_jaccard"], edge["label_a"], edge["label_b"]))

    anchor_token_set = {
        anchor["token"]
        for label_anchors in anchors.values()
        for anchor in label_anchors
    }
    matches = [match_row(item, policy_snapshot, policy_resolver) for item in corpus]
    for match in matches:
        anchor_stage = next(stage for stage in match["causal_chain"] if stage["stage"] == "anchor")
        anchor_stage["evidence_tokens"] = [token for token in match["tokens"] if token in anchor_token_set]

    confusion: dict[str, Counter[str]] = defaultdict(Counter)
    for match in matches:
        confusion[match["truth_label"]][match["predicted_label"]] += 1

    context_dependent = [
        {"label": label, "pending_phrases": list(phrases)}
        for label, phrases in CONTEXT_DEPENDENT_LABELS.items()
        if label in label_counts
    ]

    return {
        "row_count": len(corpus),
        "label_counts": dict(label_counts),
        "global_tokens": token_table,
        "anchors": anchors,
        "coupling": {"label_pairs": label_pairs, "context_dependent": context_dependent},
        "matches": matches,
        "metrics": {
            "correct": sum(match["correct"] for match in matches),
            "accuracy": round(sum(match["correct"] for match in matches) / len(corpus), 4) if corpus else 0.0,
            "confusion": {label: dict(counter) for label, counter in confusion.items()},
        },
    }
