"""上下文承接闸门：区分当前语句锚点、pending 任务承接与历史惯性耦合。

## 输入 / 输出槽位
- 输入：当前语句信号、上下文短语命中、pending 开放任务与已解出的 pending 引用。
- 输出：只读判定与证据簿记；不改写意图标签、概率排序、授权级别、出价或记忆。

## 现行判定条件
- 承接 pending 的硬条件：上下文短语命中且存在 pending 开放任务，或已解出 pending 引用。
- 裸短语、历史标签相似、上一轮产物残留都不能自动继承任务。

## 历史与边界依据
- 闸门只产出只读判定与证据簿记；任务承接由 pending 开放任务与引用解析决定，历史标签相似与上一轮残留不构成继承依据。
"""
from __future__ import annotations

from typing import Any, Optional

from .anchor_analysis import tokenize_text
from .phrases import CONFIRM, CONTINUE_OR_SAME, EXPAND

CONTEXT_PHRASES: dict[str, frozenset[str]] = {
    "continue": CONTINUE_OR_SAME,
    "confirm": CONFIRM,
    "expand": EXPAND,
}

CONTEXT_DEPENDENT_LABELS = tuple(CONTEXT_PHRASES)


def _pending_target(context: Any) -> str:
    pending = list(getattr(context, "pending", None) or [])
    return str(pending[0]).strip() if pending else ""


def _resolved_references(context: Any, text: str) -> list[dict[str, Any]]:
    if context is None:
        return []
    try:
        from .perception import perceive_turn

        signals = perceive_turn(text, context, semantic=False)
        resolved = getattr(signals, "resolved", ()) or ()
        references: list[dict[str, Any]] = []
        for ref in resolved:
            if not isinstance(ref, dict):
                continue
            references.append({
                "marker": str(ref.get("marker") or ""),
                "kind": str(ref.get("kind") or ""),
                "target": str(ref.get("target") or ""),
                "weak": bool(ref.get("weak", False)),
            })
        return references
    except (ImportError, AttributeError, TypeError, ValueError):
        return []


def _hit_phrases(label: str, text: str) -> list[str]:
    phrases = CONTEXT_PHRASES.get(label, frozenset())
    if text in phrases:
        return [label]
    return [item_label for item_label, item_phrases in CONTEXT_PHRASES.items() if text in item_phrases]


def evaluate_coupling_gate(
    text: str,
    label: str,
    context: Any = None,
    references: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """返回承接资格、依据来源、阻塞原因与锚点证据。

    Args:
        text: 当前用户语句。
        label: 已分类意图标签，只用于判断该标签是否上下文依赖。
        context: 可选对话上下文；pending 是强任务状态。
        references: 可选已解出引用；缺省时由感知层只读解析。
    """
    raw = str(text or "").strip()
    target = _pending_target(context)
    refs = list(references if references is not None else _resolved_references(context, raw))
    pending_reference = any(ref.get("kind") == "pending" and not ref.get("weak") for ref in refs)
    pending_tokens = tokenize_text(target)
    shared_anchor_overlap = sorted(set(tokenize_text(raw)) & set(pending_tokens))
    hit_phrases = _hit_phrases(label, raw)
    context_phrase = bool(hit_phrases)
    label_context_dependent = label in CONTEXT_PHRASES

    allowed_to_inherit = False
    binding_source = "none"
    block_reason: Optional[str] = None

    if target and (context_phrase or pending_reference):
        allowed_to_inherit = True
        binding_source = "pending"
    elif context_phrase:
        block_reason = "bare_context_phrase_without_pending"
    elif label_context_dependent and not pending_reference:
        block_reason = "context_dependent_label_without_pending_reference"
    else:
        binding_source = "current_statement"

    clarify_required = not allowed_to_inherit and (context_phrase or label_context_dependent)

    return {
        "allowed_to_inherit_context": allowed_to_inherit,
        "binding_source": binding_source,
        "clarify_required": clarify_required,
        "block_reason": block_reason,
        "context_label": label if label_context_dependent else "",
        "pending_target": target,
        "references": refs,
        "anchor_basis": {
            "current_tokens": tokenize_text(raw),
            "context_phrases_hit": hit_phrases,
            "shared_context_labels": list(CONTEXT_DEPENDENT_LABELS),
            "pending_target": target,
            "pending_tokens": pending_tokens,
            "shared_anchor_overlap": shared_anchor_overlap,
            "pending_reference": pending_reference,
        },
    }
