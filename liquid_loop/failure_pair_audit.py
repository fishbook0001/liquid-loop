"""本地轨迹失败配对审计：完整成功轨迹 vs 压缩失败轨迹的分叉定位，零 LLM、确定性、只读。

## 输入 / 输出槽位
- 输入：完整成功轨迹与压缩失败轨迹；输出：按事件 ID 对齐后的首个分叉事件，及成功轨迹中失败轨迹缺失的事实、状态、前置条件或结果上下文。

## 现行判定条件
- 只产出审计建议；不改写记忆、不调用模型、不做任务成功率推断。

## 历史与边界依据
- 本地机制名 trajectory-failure-pair-audit；仅借鉴 ACON 论文配对审计思路，ACON 是外部研究来源名称，不作为本地运行时模块、压缩器或训练栈名称。
"""
from __future__ import annotations

import re
from collections import Counter

LOCAL_MODULE_ID = "ll-local-failure-pair-audit"
LOCAL_MECHANISM_ID = "trajectory-failure-pair-audit"
LOCAL_DISPLAY_NAME = "液环轨迹失败配对审计"
LOCAL_NICKNAME = "配对审计"
UPSTREAM_SOURCE: dict[str, object] = {
    "label": "ACON",
    "paper_id": "arXiv:2510.00615",
    "paper_url": "https://arxiv.org/abs/2510.00615",
    "repository_url": "https://github.com/microsoft/acon",
    "proceedings_url": "https://proceedings.mlr.press/v306/kang26b.html",
    "license": "MIT",
    "adaptation_scope": [
        "成功/失败轨迹按事件 ID 对齐",
        "首个分叉事件定位",
        "缺失事实、状态、前置条件或结果上下文抽取",
    ],
    "excluded_upstream_capabilities": [
        "LoRA 压缩器蒸馏",
        "Agent LoRA 训练",
        "AppWorld/OfficeBench/8-objective QA benchmark runner",
        "外部模型权重",
        "GPU 训练栈",
        "LLM 指南优化",
    ],
}

_TOKEN = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]")

_CATEGORY_RULES = [
    ("precondition", re.compile(
        r"(?i)before|require|must|prerequisite|allowed|permission|precondition"
        r"|前置|授权|允许")),
    ("action_result", re.compile(
        r"(?i)result|output|exit|return|success|failed|error|traceback"
        r"|结果|输出|退出")),
    ("state", re.compile(
        r"(?i)state|status|flag|current|value|budget|phase|step"
        r"|状态|预算|阶段")),
]
_FACT = re.compile(r"(?i)[\w./\-]+\.(py|rs|ts|js|go|toml|json|md|yaml|yml)|fact|entity|对象|事实")


def _tokens(text: str) -> set[str]:
    return set(_TOKEN.findall((text or "").lower()))


def _event_lines(event: dict) -> list[tuple[str, str]]:
    lines: list[tuple[str, str]] = []
    for field in ("action", "state", "observation"):
        value = str(event.get(field) or "")
        if value:
            lines.append((field, value))
    facts = event.get("facts") or []
    if isinstance(facts, list):
        for fact in facts:
            if str(fact).strip():
                lines.append(("fact", str(fact)))
    return lines


def _classify(snippet: str) -> str:
    for category, pattern in _CATEGORY_RULES:
        if pattern.search(snippet):
            return category
    if _FACT.search(snippet):
        return "fact"
    return "context_fact"


def local_failure_pair_audit(success_events: list, failure_events: list) -> dict:
    """对齐成功/失败轨迹，返回首个分叉点与缺失状态审计。

    返回 dict：
      ok: 是否完成有效对齐审计；reason 记录无效原因。
      aligned: 两侧事件 ID 是否按序对齐。
      divergence: 首个分叉事件；无分叉时为 None。
      evidence: 成功轨迹中存在、失败轨迹缺失的片段及其类别。
      missing_fields: 类别计数；retained_suggestions: 去重保留片段。
    """
    invalid = _validate(success_events, failure_events)
    if invalid:
        return {**invalid, "aligned": False, "divergence": None,
                "evidence": [], "missing_fields": [], "retained_suggestions": []}

    evidence: list[dict] = []
    divergence: dict | None = None

    for index, success in enumerate(success_events):
        if index >= len(failure_events):
            divergence = {
                "index": index,
                "event_id": str(success.get("id") or ""),
                "reason": "missing_failure_event",
            }
            evidence.extend(_missing_event_evidence(success, index))
            break

        failure = failure_events[index]
        missing = _missing_lines(success, failure)
        if missing:
            divergence = {
                "index": index,
                "event_id": str(success.get("id") or ""),
                "reason": "content_drift",
            }
            for field, snippet in missing:
                evidence.append({
                    "event_id": str(success.get("id") or ""),
                    "source_field": field,
                    "category": _classify(snippet),
                    "snippet": snippet,
                })
            break

    categories = Counter(item["category"] for item in evidence)
    suggestions = []
    seen = set()
    for item in evidence:
        if item["snippet"] not in seen:
            seen.add(item["snippet"])
            suggestions.append(item["snippet"])

    return {
        "ok": True,
        "aligned": True,
        "reason": "",
        "event_count": len(success_events),
        "divergence": divergence,
        "evidence": evidence,
        "missing_fields": [
            {"category": category, "count": count}
            for category, count in sorted(categories.items())
        ],
        "retained_suggestions": suggestions,
    }


def _validate(success_events: list, failure_events: list) -> dict | None:
    if not isinstance(success_events, list) or not success_events:
        return {"ok": False, "reason": "missing_success_trajectory"}
    if not isinstance(failure_events, list) or not failure_events:
        return {"ok": False, "reason": "missing_failure_trajectory"}
    if any(not isinstance(event, dict) for event in success_events + failure_events):
        return {"ok": False, "reason": "invalid_event"}
    for index, (success, failure) in enumerate(zip(success_events, failure_events)):
        if str(success.get("id") or "") != str(failure.get("id") or ""):
            return {"ok": False, "reason": "event_id_mismatch", "index": index}
    return None


def _missing_lines(success: dict, failure: dict) -> list[tuple[str, str]]:
    failure_tokens = set()
    for _, line in _event_lines(failure):
        failure_tokens |= _tokens(line)

    missing: list[tuple[str, str]] = []
    for field, line in _event_lines(success):
        line_tokens = _tokens(line)
        if line_tokens - failure_tokens:
            missing.append((field, line))
    return missing


def _missing_event_evidence(event: dict, index: int) -> list[dict]:
    evidence = []
    for field, snippet in _event_lines(event):
        evidence.append({
            "event_id": str(event.get("id") or ""),
            "source_field": field,
            "category": _classify(snippet),
            "snippet": snippet,
        })
    return evidence


# Backward-compatible public alias: canonical local name is local_failure_pair_audit.
audit_failure_pair = local_failure_pair_audit
