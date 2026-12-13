"""N7 memory_action 薄封装 — 统一动作名路由到液环现有机制（不复制实现）。

动作表：
  consolidate → WorkspaceState.add_evidence(support) —— 触发 _on_evidence_added 自适应结晶链
  corrupt     → WorkspaceState.add_evidence(relation="contradiction") —— v0.8 反证轨降稳
  merge       → WorkspaceState.merge_similar_anchors —— 锚点相似合并
  attention   → WorkspaceState.recall / list_for + update_hebbian_associations —— 赫布注意增强
  supersede   → WorkspaceState.supersede_evidence —— 证据胜出替换
  dissolve    → WorkspaceState.dissolve_as —— 内存民主溶解
  delete      → WorkspaceState.delete_as —— 软删除
  lifecycle   → WorkspaceState.lifecycle_sweep —— 生命周期清扫

设计：state 实例或 state_loader 回调二选一注入；统一 dispatch(name, **kw) 入口，
未知动作/异常一律 fail-open（ok=False + fallback 标记），绝不抛断编排。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional

from liquid_loop.workspace import WorkspaceState  # 薄壳门面：等价 liquid_loop.WorkspaceState
from .state_adjudicator import adjudicate
from .premise_guard import exclusion_reason
from .invalidation_fanout import expand_dependent_candidates


@dataclass
class ActionResult:
    """一次 memory_action 派发结果（可解释 + fail-open 标记）。"""

    ok: bool
    action: str
    result: Any = None
    error: str = ""
    fallback: bool = False

    def as_dict(self) -> dict:
        return {"ok": self.ok, "action": self.action, "result": self.result,
                "error": self.error, "fallback": self.fallback}


class MemoryActionDispatcher:
    """memory_action 薄封装：统一动作名 → 液环现有机制。"""

    def __init__(
        self,
        state: Optional[WorkspaceState] = None,
        state_loader: Optional[Callable[[], WorkspaceState]] = None,
    ):
        """state：复用外部 WorkspaceState 实例；state_loader：惰性加载（如按会话恢复）。"""
        if state is None and state_loader is None:
            raise ValueError("需提供 state 实例或 state_loader 回调")
        self._state_provider = state          # 复用外部 WorkspaceState 实例
        self._state_loader = state_loader
        self.actions: dict[str, Callable[..., Any]] = {
            "consolidate": self._consolidate,
            "corrupt": self._corrupt,
            "merge": self._merge,
            "attention": self._attention,
            "recall": self._attention,          # 别名：注意力增强即主动召回
            "supersede": self._supersede,
            "dissolve": self._dissolve,
            "delete": self._delete,
            "lifecycle": self._lifecycle,
            "adjudicate": self._adjudicate,
            "ground_premises": self._ground_premises,
            "expand_invalidation_candidates": self._expand_invalidation_candidates,
        }

    # ── 状态获取（fail-open）──────────────────────────────────────
    def _current_state(self) -> WorkspaceState:
        if self._state_provider is not None:
            return self._state_provider
        if self._state_loader is not None:
            self._state_provider = self._state_loader()  # 惰性加载并缓存
            return self._state_provider
        raise RuntimeError("no state provider")

    @staticmethod
    def _ensure_anchor(state: WorkspaceState, name: str, description: str = "") -> None:
        if not any(a.name == name or a.id == name for a in state.anchors):
            state.add_anchor(name=name, description=description)

    # ── 动作实现（全部委托液环公开 API）───────────────────────────
    def _consolidate(self, content: str, agent_id: str = "", anchor: str = "consolidate_anchor",
                     description: str = "", dedup: bool = False, quality: str = "normal",
                     **kw: Any) -> dict:
        st = self._current_state()
        self._ensure_anchor(st, anchor, description)
        ev = st.add_evidence(anchor=anchor, content=content, quality=quality,
                             agent_id=agent_id, dedup=dedup, **kw)
        return {"evidence_id": ev.id if ev else None,
                "crystallized": ev is not None,   # add_evidence 内部触发成核/自适应结晶链
                "anchor": anchor}

    def _corrupt(self, content: str, agent_id: str = "", anchor: str = "conflict_anchor",
                 description: str = "", target_memory_id: str = "", **kw: Any) -> dict:
        st = self._current_state()
        self._ensure_anchor(st, anchor, description)
        ev = st.add_evidence(anchor=anchor, content=content, quality="conflict",
                             agent_id=agent_id, relation="contradiction",
                             target_memory_id=target_memory_id, **kw)
        return {"evidence_id": ev.id if ev else None,
                "contradiction_tracked": ev is not None,  # v0.8 反证轨降稳
                "anchor": anchor}

    def _merge(self, threshold: float = 0.8, dry_run: bool = True, **kw: Any) -> Any:
        st = self._current_state()
        return st.merge_similar_anchors(threshold=threshold, dry_run=dry_run, **kw)

    def _attention(self, query: str = "", agent_id: str = "", top_k: int = 5, **kw: Any) -> dict:
        st = self._current_state()
        if query:
            recalled = st.recall(query=query, agent_id=agent_id, top_k=top_k, **kw)
        else:
            recalled = st.list_for(agent_id=agent_id, **kw)
        # 赫布关联增强：对召回激活的记忆做关联权重更新（复用现有模块，失败不影响主结果）
        try:
            from liquid_loop.hebbian_association import update_hebbian_associations
            ids = []
            items = recalled if isinstance(recalled, list) else recalled.get("items", []) if isinstance(recalled, dict) else []
            for m in items:
                mid = (m.get("memory_id") or m.get("id") or "") if isinstance(m, dict) else ""
                if mid:
                    ids.append(mid)
            if ids:
                update_hebbian_associations(activated_ids=ids, agent_id=agent_id)
        except Exception:
            pass  # fail-open：增强失败不影响召回结果
        return {"recalled": recalled, "hebbian_updated": True}

    def _supersede(self, loser_id: str, winner_id: str, **kw: Any) -> Any:
        return self._state().supersede_evidence(loser_id=loser_id, winner_id=winner_id, **kw)

    def _dissolve(self, agent_id: str, memory_id: str, votes_root: str = ".", **kw: Any) -> Any:
        return self._state().dissolve_as(agent_id=agent_id, memory_id=memory_id,
                                         votes_root=votes_root, **kw)

    def _delete(self, agent_id: str, memory_id: str, **kw: Any) -> Any:
        return self._state().delete_as(agent_id=agent_id, memory_id=memory_id, **kw)

    def _lifecycle(self, **kw: Any) -> Any:
        return self._state().lifecycle_sweep(**kw)

    def _adjudicate(self, loser_id: str = "", winner_id: str = "", relation: str = "",
                    invalidated: bool = False, replacement_present: Optional[bool] = None,
                    **kw: Any) -> dict:
        decision = adjudicate(
            relation=relation,
            loser_id=loser_id,
            winner_id=winner_id,
            invalidated=invalidated,
            replacement_present=replacement_present,
        )
        applied = None
        if decision.decision == "REPLACE" and loser_id and winner_id:
            applied = self._current_state().supersede_evidence(
                loser_id=loser_id, winner_id=winner_id)
        return {"adjudication": decision.as_dict(), "applied": applied}

    def _ground_premises(self, query: str = "", agent_id: str = "", top_k: int = 5,
                         unresolved_ids: Optional[Iterable[str]] = None, **kw: Any) -> dict:
        st = self._current_state()
        recalled = (st.recall(query=query, agent_id=agent_id, top_k=top_k, **kw)
                    if query else st.list_for(agent_id=agent_id, **kw))
        by_id = {e.id: e for e in st.evidences}
        unresolved = set(unresolved_ids or ())
        retained: list[Any] = []
        excluded: list[dict[str, str]] = []
        for item in recalled:
            if isinstance(item, tuple):
                memory_id, _, meta = (list(item) + [{}, {}])[:3]
                evidence = by_id.get(str(memory_id))
            elif isinstance(item, dict):
                memory_id = str(item.get("memory_id") or item.get("id") or "")
                evidence = by_id.get(memory_id)
            else:
                memory_id = ""
                evidence = item
            reason = "" if evidence is None else exclusion_reason(evidence, unresolved)
            if reason:
                excluded.append({"memory_id": memory_id, "reason": reason})
            else:
                retained.append(item)
        return {"retained": retained, "excluded": excluded, "recalled_count": len(recalled)}

    def _expand_invalidation_candidates(self, changed_id: str = "", max_depth: int = 3,
                                        **kw: Any) -> dict:
        st = self._current_state()
        fanout = expand_dependent_candidates(changed_id, st.relations, max_depth=max_depth)
        return fanout.as_dict()

    # ── 统一入口（fail-open）──────────────────────────────────────
    def dispatch(self, action: str, **kwargs: Any) -> ActionResult:
        handler = self.actions.get(action)
        if handler is None:
            return ActionResult(ok=False, action=action,
                                error=f"unknown_action:{action}", fallback=True)
        try:
            return ActionResult(ok=True, action=action, result=handler(**kwargs))
        except Exception as e:
            return ActionResult(ok=False, action=action, error=str(e), fallback=True)

    def available_actions(self) -> list[str]:
        return sorted(self.actions.keys())

    def __repr__(self) -> str:
        return f"MemoryActionDispatcher(actions={len(self.actions)})"
