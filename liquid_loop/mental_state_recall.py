"""
轻量心智状态召回（蒸馏 MindMem arXiv:2611.16223v3 / 2026-12-03）
=================================================================
论文的核心不是「再做一个向量库」，而是「先判断此刻该怎么回应，再选状态、
再沿 provenance 取证据」。本模块只做可运行的机制模拟：

  select_state_evidence(query, recent_context, character_spec, state_slots,
                        episodic_candidates, cutoff_turn)

它不训练 2B reasoner，也不复刻论文的 40 维 schema；它用可解释的词面匹配
做状态选择 + 源链恢复，目的是给液环一个可插拔的「先选状态、再取证据」骨架。
生产环境可把 _score 换成模型打分，接口不变。

边界：
  - 只返回输入中存在的 ID，绝不编造；
  - cutoff_turn 之后的证据排除；
  - visibility=False 的状态跳过；
  - query_attribution 与状态 attribution 不一致时跳过（真实用户/化身不混）；
  - 空状态 → 空选择，但仍返回 thinking，便于上层区分「没得选」与「没选」。
"""

from __future__ import annotations

import re
from typing import Any, Iterable

_CJK = re.compile(r"[\u4e00-\u9fff]")
_WORD = re.compile(r"[a-zA-Z0-9_]+")


def _tokens(text: str) -> set[str]:
    """中英混合的轻量 token：英文词 + 中文单字/双字。"""
    text = (text or "").lower()
    out = set(_WORD.findall(text))
    chars = _CJK.findall(text)
    out.update(chars)
    out.update("".join(chars[i:i + 2]) for i in range(len(chars) - 1))
    return out


def _score(query: str, text: str) -> float:
    q, t = _tokens(query), _tokens(text)
    if not q or not t:
        return 0.0
    return len(q & t) / max(1, len(q))


def _text_of(item: dict[str, Any]) -> str:
    return str(item.get("text") or item.get("summary") or item.get("content") or "")


def _turn_of(item: dict[str, Any]) -> int | None:
    raw = item.get("turn", item.get("created_at_turn"))
    try:
        return int(raw) if raw is not None else None
    except Exception:
        return None


def select_state_evidence(
    query: str,
    recent_context: str = "",
    character_spec: str = "",
    state_slots: Iterable[dict[str, Any]] | None = None,
    episodic_candidates: Iterable[dict[str, Any]] | None = None,
    cutoff_turn: int | None = None,
    *,
    max_states: int = 3,
    max_episodes: int = 5,
    min_state_score: float = 0.05,
    query_attribution: str | None = None,
) -> dict[str, Any]:
    """先选状态、再取源链证据的轻量实现。

    in:
      query: 当前话语
      recent_context: 最近几轮上下文
      character_spec: 角色设定（用于 thinking，不直接打分）
      state_slots: [{id, text/summary, source_ids, turn, visibility, attribution}]
      episodic_candidates: [{id, text, source_ids, turn}]
      cutoff_turn: 只允许 <= 该轮的状态/片段
    out:
      {thinking, selected_state_ids, selected_episode_ids, resolved_source_ids}
    edge:
      空状态 → 空选择但仍给 thinking；cutoff 之后排除；不可见跳过；
      query_attribution 与状态 attribution 不一致时跳过；ID 必为输入子集。
    """
    slots = list(state_slots or [])
    episodes = list(episodic_candidates or [])
    context = f"{query} {recent_context}".strip()

    def visible(item: dict[str, Any]) -> bool:
        if not item.get("visibility", True):
            return False
        turn = _turn_of(item)
        if cutoff_turn is not None and turn is not None and turn > cutoff_turn:
            return False
        if query_attribution and item.get("attribution"):
            if str(item["attribution"]) != str(query_attribution):
                return False
        return True

    candidates = [s for s in slots if visible(s)]
    scored = sorted(
        ((_score(context, _text_of(s)), s) for s in candidates),
        key=lambda x: x[0], reverse=True,
    )
    selected_slots = [s for score, s in scored if score >= min_state_score][:max_states]

    state_ids = [str(s.get("id")) for s in selected_slots if s.get("id") is not None]
    state_sources: set[str] = set()
    for s in selected_slots:
        state_sources.update(str(x) for x in (s.get("source_ids") or []))

    selected_episodes = []
    for ep in episodes:
        if not visible(ep):
            continue
        ep_sources = {str(x) for x in (ep.get("source_ids") or [])}
        if (ep_sources & state_sources) or _score(context, _text_of(ep)) >= min_state_score:
            selected_episodes.append(ep)

    selected_episodes = selected_episodes[:max_episodes]
    episode_ids = [str(e.get("id")) for e in selected_episodes if e.get("id") is not None]
    blocked_sources = {str(ep.get("id")) for ep in episodes if not visible(ep)}
    resolved = sorted((state_sources | {
        str(x) for e in selected_episodes for x in (e.get("source_ids") or [])
    }) - blocked_sources)

    if not candidates:
        thinking = "no accessible state"
    else:
        thinking = (
            f"query={query.strip()[:80]!r}; "
            f"state={state_ids or 'none'}; "
            f"episode={episode_ids or 'none'}"
        )
    return {
        "thinking": thinking,
        "selected_state_ids": state_ids,
        "selected_episode_ids": episode_ids,
        "resolved_source_ids": resolved,
    }
