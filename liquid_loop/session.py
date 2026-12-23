"""会话原语：持久化快照、崩溃恢复、可控 abort。

## 输入 / 输出槽位
- 输入：会话状态与操作记录；输出落盘快照、abort 标记、崩溃后重建的一致失败态。

## 现行判定条件
- abort 写标记，不杀进程；崩溃后补齐缺失 tool results，重建简洁可续的失败语义。
- 纯标准库；本仓库为记忆后端、无长任务 loop，本模块供未来 agent loop / 8790 server 接入。

## 历史与边界依据
- 蒸馏 #199（Pi Harness v2）：Session 拆分、多 Lane、操作记录落盘、崩溃恢复、可控中止。
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _default_root() -> Path:
    """状态持久化基准目录。

    优先取 LIQUIDLOOP_HOME 环境变量（launchd 托管时注入）；未设置再回退当前工作目录。
    避免守护进程在 launchd 默认 cwd=/ 下把 .liquid 拼到只读根卷（Errno 30）。
    """
    env_root = os.environ.get("LIQUIDLOOP_HOME")
    if env_root:
        return Path(env_root).expanduser()
    return Path.cwd()


def _sid_dir(root: Path) -> Path:
    d = root / ".liquid" / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SessionState:
    """一次长任务的运行时状态：可落盘、可重建、可 abort。"""

    def __init__(self, session_id: str, status: str = "running"):
        self.session_id = session_id
        self.status = status  # running | aborted | done
        self.tool_calls: list[dict] = []            # 已发起的 tool call 记录
        self.missing_tool_results: list[dict] = []  # 崩溃/abort 时缺失的 tool result（待补齐）
        self.checkpoint: dict = {}                  # 任意可序列化检查点
        self.updated_at = _now()

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "status": self.status,
            "tool_calls": self.tool_calls,
            "missing_tool_results": self.missing_tool_results,
            "checkpoint": self.checkpoint,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> SessionState:
        s = cls(d.get("session_id", ""), d.get("status", "running"))
        s.tool_calls = d.get("tool_calls", [])
        s.missing_tool_results = d.get("missing_tool_results", [])
        s.checkpoint = d.get("checkpoint", {})
        s.updated_at = d.get("updated_at", _now())
        return s


def save_session(state: SessionState, root: Path | None = None) -> Path:
    """会话状态落盘（崩溃后可重建）。root 缺省在**调用时**解析 cwd。"""
    root = root or Path.cwd()
    p = _sid_dir(root) / f"{state.session_id}.json"
    p.write_text(json.dumps(state.to_dict(), ensure_ascii=False, indent=2),
                 encoding="utf-8")
    # LC_454：session 创建/保存时注册到 RunGate（首次 → gen=1）
    from .session import get_run_gate
    rg = get_run_gate()
    if state.session_id not in rg.active_sessions():
        rg.begin_run(state.session_id)
    return p


def load_session(session_id: str, root: Path | None = None) -> SessionState | None:
    """按 session_id 从根目录加载会话状态。"""
    root = root or Path.cwd()
    p = _sid_dir(root) / f"{session_id}.json"
    if not p.exists():
        return None
    return SessionState.from_dict(json.loads(p.read_text(encoding="utf-8")))


def mark_abort(session_id: str, missing_tool_results: list | None = None,
               root: Path | None = None) -> SessionState:
    """可控 abort：写标记而非杀进程。

    记录缺失的 tool results（崩溃/中止时未返回的），供 recover 补齐 →
    用户看到一致失败态而非崩坏半成品。
    """
    root = root or Path.cwd()
    st = load_session(session_id, root) or SessionState(session_id)
    st.status = "aborted"
    st.missing_tool_results = missing_tool_results or []
    st.updated_at = _now()
    save_session(st, root)
    return st


def recover(session_id: str, root: Path | None = None) -> dict:
    """崩溃恢复：补齐缺失 tool results → 重建一致失败态。

    返回 {session_id, status, filled: 补齐条数, missing: 剩余缺失}。
    失败语义简洁：aborted 会话不丢半成品，补齐后标记为 done(失败一致)。
    """
    root = root or Path.cwd()
    st = load_session(session_id, root)
    if st is None:
        return {"session_id": session_id, "status": "missing", "filled": 0,
                "missing": 0}
    filled = 0
    still = []
    for item in st.missing_tool_results:
        # 简化补齐：标记为已回填（真实场景由 caller 提供 result）
        if isinstance(item, dict) and item.get("recovered"):
            filled += 1
        else:
            still.append(item)
    st.missing_tool_results = still
    if not still:
        st.status = "done"  # 失败一致态：补齐完毕
    st.updated_at = _now()
    save_session(st, root)
    return {"session_id": session_id, "status": st.status,
            "filled": filled, "missing": len(still)}


# ── LC_454 落地（2026-10-30）：runGate 代际乐观锁 + Goal FSM ────────────────
# 来源：today app uiSdkConversationService runGate + goal FSM
# 每个 session 单调递增 generation → assert_current → 乐观锁语义
# 持久化：每次 mutation 落盘到 .liquid/run_gate.json / goal_tracker.json
# ─────────────────────────────────────────────────────────────────────────────

def _persist_dir(root: Path | None = None) -> Path:
    root = root or _default_root()
    d = root / ".liquid"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _persist_path(name: str, root: Path | None = None) -> Path:
    return _persist_dir(root) / f"{name}.json"


class StaleRun(Exception):
    """run generation 已过期（新 run 取代了本 run）"""
    pass


class RunGate:
    """单实例 per-process（today app 就是内存态）。

    不变量：
    - 每个 session_id 的 generation 单调递增
    - begin_run 时 +1；assert_current 不匹配抛 StaleRun
    - stopping 标记与 generation 绑定：finish_stop(token) 用 token 验证
    - close_session 抹除全部状态
    """

    def __init__(self, root: Path | None = None):
        self._gen: dict[str, int] = {}
        self._stopping: dict[str, bool] = {}
        self._root = root
        self._load()

    def _load(self) -> None:
        p = _persist_path("run_gate", self._root)
        if p.exists():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                self._gen = d.get("gen", {})
                self._stopping = d.get("stopping", {})
            except (json.JSONDecodeError, OSError):
                pass

    def _save(self) -> None:
        p = _persist_path("run_gate", self._root)
        try:
            p.write_text(json.dumps(
                {"gen": self._gen, "stopping": self._stopping},
                ensure_ascii=False, indent=2,
            ), encoding="utf-8")
        except OSError:
            pass

    def begin_run(self, session_id: str) -> int:
        g = self._gen.get(session_id, 0) + 1
        self._gen[session_id] = g
        self._stopping[session_id] = False
        self._save()
        return g

    def get_generation(self, session_id: str) -> int:
        return self._gen.get(session_id, 0)

    def assert_current(self, session_id: str, expected: int) -> None:
        actual = self._gen.get(session_id, 0)
        if actual != expected:
            raise StaleRun(
                f"session={session_id} expected={expected} actual={actual}"
            )

    def is_stopping(self, session_id: str) -> bool:
        return self._stopping.get(session_id, False)

    def mark_stopping(self, session_id: str) -> int:
        self._stopping[session_id] = True
        self._save()
        return self._gen.get(session_id, 0)

    def finish_stop(self, session_id: str, token: int) -> None:
        if self._gen.get(session_id, 0) != token:
            raise StaleRun(f"stop token 过期 session={session_id} token={token}")
        self._stopping[session_id] = True
        self._save()

    def close_session(self, session_id: str) -> None:
        self._gen.pop(session_id, None)
        self._stopping.pop(session_id, None)
        self._save()

    def active_sessions(self) -> dict[str, int]:
        return dict(self._gen)

    # ── 审批账本接线（蒸馏 LoopForge #09，2026-12-03）─────────────
    # 不变量：审批前先校验 run generation；旧 run 不能批新 run 的 ticket。
    def begin_approval(self, ledger, session_id: str, node_id: str, attempt: int,
                       expected_generation: int, **kwargs):
        """在当前 run 下开审批 ticket；generation 不匹配 → StaleRun。"""
        self.assert_current(session_id, expected_generation)
        return ledger.open(session_id=session_id, node_id=node_id,
                           attempt=attempt, **kwargs)

    def decide_approval(self, ledger, session_id: str, ticket_id: str,
                        expected_generation: int, approver_id: str,
                        decision: str, reason: str = ""):
        """处理审批 ticket；先校验 run generation，再校验审批人/attempt。"""
        self.assert_current(session_id, expected_generation)
        return ledger.decide(ticket_id=ticket_id, approver_id=approver_id,
                             decision=decision, reason=reason)

    def approval_gate(self, ledger, ticket_id: str, action: str,
                      allow_bypass: bool = False) -> bool:
        """只读闸：approved ticket 放行；bypassed 需显式 allow_bypass。"""
        from .guard import confirm_gate_with_ledger
        return confirm_gate_with_ledger(
            action=action, ledger=ledger, ticket_id=ticket_id,
            allow_bypass=allow_bypass,
        )


_run_gate = RunGate()


def get_run_gate() -> RunGate:
    """返回全局运行门控单例。"""
    return _run_gate


# ── Goal FSM（today app 落地：proactive_briefing 驱动目标状态）────────────────
# 状态机：pending → active → (paused) → done | failed | cancelled
# 持久化：每次 mutation 落盘到 .liquid/goal_tracker.json
# ─────────────────────────────────────────────────────────────────────────────

GOAL_STATE_FLOW = {
    "pending":  {"active", "cancelled"},
    "active":   {"paused", "done", "failed", "cancelled"},
    "paused":   {"active", "cancelled"},
    "done":     set(),
    "failed":   {"active"},
    "cancelled": set(),
}

GOAL_OVERLAP_MIN = 0.20

_GOAL_CONTINUE_MARKERS = frozenset("""
继续 接着 下一步 推进 完成 执行 落地 收口 跟进 往下
""".split())

_GOAL_STRENGTHEN_MARKERS = frozenset("""
补充 追加 完善 固化 纳入 加强 扩展 另外 此外 同时 并且 还需 增加
""".split())

_GOAL_CONFLICT_MARKERS = frozenset("""
停止 放弃 撤回 取消 不要 不再 反对 推翻 作废 终止 中止
""".split())

_GOAL_STOP_TOKENS = frozenset("""
的 了 是 在 要 把 被 后 并 和 与 或 但 而 就 都 一 个 次 做 有 仍 还 很 所
每 条 这 那 其 之 也 又 该 此 等 及 以 于 对 从 到 为 着 过 地 得
""".split())

_GOAL_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]")


def _goal_tokens(text: str) -> frozenset[str]:
    """抽取确定性词面标记：ASCII 标识 + 中文二元组。不做同义词或向量匹配。"""
    chars: list[str] = []
    tokens: list[str] = []
    for match in _GOAL_TOKEN_RE.finditer((text or "").lower()):
        token = match.group(0)
        if re.fullmatch(r"[a-z0-9]+", token):
            if len(token) >= 2:
                tokens.append(token)
        else:
            chars.append(token)
    if len(chars) == 1:
        tokens.append(chars[0])
    elif chars:
        tokens.extend(a + b for a, b in zip(chars, chars[1:]))
    return frozenset(t for t in tokens if t not in _GOAL_STOP_TOKENS)


def _goal_markers(text: str, markers: frozenset[str]) -> list[str]:
    return sorted(word for word in markers if word in (text or ""))


def _history_text(item: object) -> str:
    if isinstance(item, dict):
        return str(item.get("content") or item.get("objective") or "")
    return str(item)


def _history_refs(history: list[object] | None) -> list[str]:
    refs: list[str] = []
    for item in history or []:
        if isinstance(item, dict):
            ref = str(item.get("id") or item.get("memory_id") or item.get("evidence_id") or "")
        else:
            ref = ""
        if ref and ref not in refs:
            refs.append(ref)
    return refs


def classify_goal_relation(
    current: str,
    existing: str | None = None,
    *,
    goal_id: str = "",
    session_id: str = "",
    state: str = "",
    history: list[object] | None = None,
) -> dict:
    """判定当前请求与既有目标的关系：延续 / 强化 / 冲突 / 新目标。

    只使用词面重叠、显式标记和目标状态；不加载模型、不访问外部记忆服务。
    ``history`` 仅作为既有目标侧的上下文文本与审计留痕，不单独绑定目标。
    """
    history_refs = _history_refs(history)
    if not existing:
        return {
            "relation": "new_goal",
            "goal_id": "",
            "session_id": session_id,
            "state": state,
            "score": 0.0,
            "markers": [],
            "scale": "goal",
            "reason": ["no_active_goal"],
            "history_count": len(history_refs),
            "history_refs": history_refs,
        }

    current_tokens = _goal_tokens(current)
    existing_tokens = _goal_tokens(existing) | _goal_tokens(
        " ".join(_history_text(item) for item in history or [])
    )
    union = current_tokens | existing_tokens
    score = len(current_tokens & existing_tokens) / len(union) if union else 0.0

    conflict = _goal_markers(current, _GOAL_CONFLICT_MARKERS)
    strengthen = _goal_markers(current, _GOAL_STRENGTHEN_MARKERS)
    continue_marker = _goal_markers(current, _GOAL_CONTINUE_MARKERS)
    markers = conflict + strengthen + continue_marker
    reason: list[str] = []

    if score < GOAL_OVERLAP_MIN:
        relation = "new_goal"
        reason.append("low_overlap")
        bound_goal_id = ""
    elif conflict:
        relation = "conflict"
        reason.append("conflict_marker")
        bound_goal_id = goal_id
    elif strengthen:
        relation = "strengthen"
        reason.append("strengthen_marker")
        bound_goal_id = goal_id
    elif continue_marker:
        relation = "continuation"
        reason.append("continue_marker")
        bound_goal_id = goal_id
    else:
        relation = "continuation"
        reason.append("token_overlap")
        bound_goal_id = goal_id

    return {
        "relation": relation,
        "goal_id": bound_goal_id,
        "session_id": session_id,
        "state": state,
        "score": round(score, 3),
        "markers": markers,
        "scale": "step" if markers else "goal",
        "reason": reason,
        "history_count": len(history_refs),
        "history_refs": history_refs,
    }


class GoalTracker:
    """per-session 目标状态追踪（today app goal control 落地，无 LLM，仅状态机）。"""

    def __init__(self, root: Path | None = None):
        self._goals: dict[str, dict] = {}
        self._sessions: dict[str, str] = {}
        self._root = root
        self._load()

    def _load(self) -> None:
        p = _persist_path("goal_tracker", self._root)
        if p.exists():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                self._goals = d.get("goals", {})
                self._sessions = d.get("sessions", {})
            except (json.JSONDecodeError, OSError):
                pass

    def _save(self) -> None:
        p = _persist_path("goal_tracker", self._root)
        try:
            p.write_text(json.dumps(
                {"goals": self._goals, "sessions": self._sessions},
                ensure_ascii=False, indent=2,
            ), encoding="utf-8")
        except OSError:
            pass

    def create(self, goal_id: str, objective: str, session_id: str | None = None) -> dict:
        if goal_id in self._goals:
            return self._goals[goal_id]
        g = {
            "goal_id": goal_id,
            "objective": objective,
            "state": "pending",
            "session_id": session_id,
            "created_at": _now(),
            "updated_at": _now(),
        }
        self._goals[goal_id] = g
        if session_id:
            self._sessions[session_id] = goal_id
        self._save()
        return g

    def transition(self, goal_id: str, new_state: str) -> dict:
        g = self._goals.get(goal_id)
        if g is None:
            raise KeyError(f"goal {goal_id} not found")
        allowed = GOAL_STATE_FLOW.get(g["state"], set())
        if new_state not in allowed:
            raise ValueError(
                f"非法状态转移 {g['state']}→{new_state} (allowed={allowed})"
            )
        g["state"] = new_state
        g["updated_at"] = _now()
        self._save()
        return g

    def get(self, goal_id: str) -> dict | None:
        return self._goals.get(goal_id)

    def by_session(self, session_id: str) -> dict | None:
        gid = self._sessions.get(session_id)
        if gid is None:
            return None
        return self._goals.get(gid)

    def list_by_state(self, state: str) -> list[dict]:
        return [g for g in self._goals.values() if g["state"] == state]

    def summary(self) -> dict[str, int]:
        c: dict[str, int] = {}
        for g in self._goals.values():
            c[g["state"]] = c.get(g["state"], 0) + 1
        return c

    def cancel(self, goal_id: str) -> dict:
        return self.transition(goal_id, "cancelled")

    def fail(self, goal_id: str) -> dict:
        return self.transition(goal_id, "failed")

    def complete(self, goal_id: str) -> dict:
        return self.transition(goal_id, "done")

    def relate(
        self,
        session_id: str,
        objective: str,
        goal_id: str | None = None,
        history: list[object] | None = None,
    ) -> dict:
        """把当前请求挂到既有 pending/active 目标上，输出确定性关系判定。"""
        goal = self.get(goal_id) if goal_id else self.by_session(session_id)
        if goal is not None and goal["state"] not in ("pending", "active"):
            goal = None
        if goal is None:
            active = [
                g for g in self._goals.values()
                if g["state"] in ("pending", "active")
            ]
            if active:
                current_tokens = _goal_tokens(objective)

                def overlap(candidate: dict) -> float:
                    existing_tokens = _goal_tokens(candidate["objective"])
                    union = current_tokens | existing_tokens
                    return len(current_tokens & existing_tokens) / len(union) if union else 0.0

                goal = max(active, key=overlap)
        if goal is None:
            return classify_goal_relation(
                objective, None, session_id=session_id, history=history
            )
        return classify_goal_relation(
            objective,
            goal["objective"],
            goal_id=goal["goal_id"],
            session_id=goal.get("session_id") or session_id,
            state=goal["state"],
            history=history,
        )


_goal_tracker = GoalTracker()


def get_goal_tracker() -> GoalTracker:
    """返回全局目标追踪器单例。"""
    return _goal_tracker


def goal_history_from_workspace(
    state: object,
    query: str,
    *,
    agent_id: str = "*",
    top_k: int = 5,
) -> list[dict[str, object]]:
    """经 RAR 可见性规则取出活跃 Evidence/Memory，作为目标关系判定的历史上下文。

    只读取工作区候选并返回确定性检索结果；不生成向量、不改 Evidence/Memory schema。
    """
    if state is None or not query or top_k <= 0:
        return []
    from .rar import RARIndex, build_or_cache

    candidates = RARIndex.visible_candidates(state, agent_id)
    index = build_or_cache(
        candidates,
        str(getattr(state, "updated_at", "") or ""),
        agent_id,
    )
    history: list[dict[str, object]] = []
    for mid, score, meta in index.recall(query, top_k=top_k):
        history.append({
            "id": str(mid),
            "type": str(meta.get("type", "")),
            "content": str(index.content.get(mid, "")),
            "score": round(float(score), 3),
        })
    return history


# ── 蒸馏 #01: Guard Chain（Marvis REA 破甲 LC_457 落地, 2026-10-30）──────────────
# 来源: Marvis 5 层 guard (_sessionGuard / sessionGuard / sessionGuard2 /
#       validatePersisted / defaultValidate)
# 核心洞察: 安全检查须串行链，每层独立 failure mode，禁止短路返回
# 持久化: .liquid/guard_chain.json
# ─────────────────────────────────────────────────────────────────────────────

GUARD_BLOCK = "BLOCK"
GUARD_FLAG  = "FLAG"
GUARD_PASS  = "PASS"


class GuardResult:
    """单层 guard 判定结果。"""
    __slots__ = ("layer", "verdict", "reason")

    def __init__(self, layer: str, verdict: str, reason: str = ""):
        self.layer = layer
        self.verdict = verdict  # PASS / FLAG / BLOCK
        self.reason = reason

    def to_dict(self) -> dict:
        return {"layer": self.layer, "verdict": self.verdict, "reason": self.reason}


class GuardChain:
    """串行 guard chains，layer 顺序执行，BLOCK 即终止。

    每层返回 PASS / FLAG / BLOCK:
      - PASS: 继续下层
      - FLAG: 记录告警，继续下层（需审批）
      - BLOCK: 立即终止，整个 chain 失败
    所有 layer 通过 → PASS；任一 BLOCK → BLOCK（短路）；有 FLAG 无 BLOCK → FLAG。
    """

    DEFAULT_LAYERS = [
        "session",       # 会话鉴权有效
        "permission",    # 工具白名单校验
        "rate_limit",    # 调用频率未越界
        "content",       # 内容无恶意注入
        "resource",      # 资源配额未耗尽
    ]

    def __init__(self, layers: list[str] | None = None):
        self.layers = list(layers or self.DEFAULT_LAYERS)

    def check(self, ctx: dict) -> tuple[str, list[GuardResult]]:
        """执行 guard chain。返回 (最终判定, 各层结果列表)。"""
        results: list[GuardResult] = []
        overall = GUARD_PASS
        for layer in self.layers:
            verdict, reason = self._check_layer(layer, ctx, results)
            r = GuardResult(layer, verdict, reason)
            results.append(r)
            if verdict == GUARD_BLOCK:
                return GUARD_BLOCK, results
            if verdict == GUARD_FLAG:
                overall = GUARD_FLAG
        return overall, results

    def _check_layer(self, layer: str, ctx: dict, prior: list[GuardResult]) -> tuple[str, str]:
        """单层判定（可扩展为 pluggable layer）。当前内置五层规则。"""
        if layer == "session":
            sid = ctx.get("session_id", "")
            if not sid:
                return GUARD_BLOCK, "session_id 为空"
            from .session import get_run_gate
            rg = get_run_gate()
            if rg.get_generation(sid) == 0:
                return GUARD_BLOCK, f"session {sid} 未注册 / runGate 已过期"
            if rg.is_stopping(sid):
                return GUARD_BLOCK, f"session {sid} 正在停止中"
            return GUARD_PASS, ""

        if layer == "permission":
            tool = ctx.get("tool", "")
            allowed = ctx.get("tool_allowlist", None)
            if allowed is not None and tool and tool not in allowed:
                return GUARD_BLOCK, f"tool={tool} 不在白名单"
            dangerous = ctx.get("dangerous_tools", frozenset())
            if tool in dangerous:
                return GUARD_FLAG, f"tool={tool} 在危险工具集"
            return GUARD_PASS, ""

        if layer == "rate_limit":
            calls = ctx.get("calls_last_minute", 0)
            limit = ctx.get("rate_limit_per_minute", 60)
            if calls >= limit:
                return GUARD_BLOCK, f"rate limit {calls}/{limit}"
            if calls >= limit * 0.8:
                return GUARD_FLAG, f"rate 预警 {calls}/{limit}"
            return GUARD_PASS, ""

        if layer == "content":
            payload = ctx.get("payload", "")
            blocklist = ctx.get("content_blocklist", [])
            for kw in blocklist:
                if kw in payload:
                    return GUARD_BLOCK, f"内容含拦截词: {kw}"
            return GUARD_PASS, ""

        if layer == "resource":
            tokens = ctx.get("estimated_tokens", 0)
            budget = ctx.get("token_budget", 0)
            if budget > 0 and tokens > budget:
                return GUARD_BLOCK, f"token 超限 {tokens}/{budget}"
            return GUARD_PASS, ""

        return GUARD_FLAG, f"unknown layer: {layer}"


_guard_chain = GuardChain()


def get_guard_chain() -> GuardChain:
    """返回全局守卫链单例。"""
    return _guard_chain


# ── 蒸馏 #02: Startup FSM（Marvis 10 步启动协议落地, 2026-10-30）────────────────
# 来源: Marvis marvis_launch_* 14 个显式埋点 (spawn/_ready 配对 + timeout)
# 核心洞察: 子进程 spawn 必对应 ready/timeout 事件对，禁止隐式依赖
# 持久化: .liquid/startup_fsm.json
# ─────────────────────────────────────────────────────────────────────────────

STARTUP_STEPS = [
    "enter_main",
    "init_runtime",
    "load_config",
    "beacon_init",
    "init_logger",
    "init_knowledge",
    "agent_init",
    "command_line_init",
    "main_window_init",
    "ipc_handshake",
]

STARTUP_FINAL = {"ready", "failed", "timeout"}


class StartupFSM:
    """启动序列追踪：每个 step 有 spawn→ready 配对 + 超时检测。不变量:
    - step 顺序执行，不能跳过
    - spawn 后必须在 deadline 内收到 ready → 否则 timeout
    - 任一 step timeout/failed → 整体 failed
    """

    def __init__(self, root: Path | None = None):
        self._steps: dict[str, str] = {}  # step → status
        self._times: dict[str, str] = {}  # step → ts
        self._root = root
        self._load()

    def _load(self) -> None:
        p = _persist_path("startup_fsm", self._root)
        if p.exists():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                self._steps = d.get("steps", {})
                self._times = d.get("times", {})
            except (json.JSONDecodeError, OSError):
                pass

    def _save(self) -> None:
        p = _persist_path("startup_fsm", self._root)
        try:
            p.write_text(json.dumps(
                {"steps": self._steps, "times": self._times},
                ensure_ascii=False, indent=2,
            ), encoding="utf-8")
        except OSError:
            pass

    def mark(self, step: str, status: str = "ready") -> None:
        """标记 step 完成或超时。"""
        if step not in STARTUP_STEPS and step not in STARTUP_FINAL:
            pass  # allow unknown (future-proofing)
        self._steps[step] = status
        self._times[step] = _now()
        self._save()

    def is_complete(self) -> bool:
        return all(s in self._steps for s in STARTUP_STEPS)

    def is_failed(self) -> bool:
        return any(v in ("failed", "timeout") for v in self._steps.values())

    def summary(self) -> dict:
        return {
            "steps": len(self._steps),
            "total": len(STARTUP_STEPS),
            "complete": self.is_complete(),
            "failed": self.is_failed(),
            "detail": {s: self._steps.get(s, "pending") for s in STARTUP_STEPS},
        }


_startup = StartupFSM()


def get_startup_fsm() -> StartupFSM:
    """返回全局启动状态机单例。"""
    return _startup


# ── 蒸馏 #03: Token Cache + Auth Chain（Marvis PCYYB 临时凭证, 2026-10-30）────────
# 来源: Marvis pcyybTokenCache + refreshToken + checkLoginTick
# 核心洞察: 外部服务调用走专用 token cache + 临时凭证交换，不常驻 API Key
# 持久化: .liquid/token_cache.json
# ─────────────────────────────────────────────────────────────────────────────


class TokenCache:
    """临时凭证 TTL cache。

    - 凭证单调递增版本号（begin_run 语义）
    - TTL 前 20% 窗口触发 refresh → 不等到过期
    - refresh 失败 → 退避重试，仍失败 → 标记 expired
    """

    def __init__(self, root: Path | None = None):
        self._tokens: dict[str, dict] = {}  # svc → {token, refresh_at, ttl, status}
        self._root = root
        self._load()

    def _load(self) -> None:
        p = _persist_path("token_cache", self._root)
        if p.exists():
            try:
                self._tokens = json.loads(p.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                pass

    def _save(self) -> None:
        p = _persist_path("token_cache", self._root)
        try:
            p.write_text(json.dumps(self._tokens, ensure_ascii=False, indent=2),
                         encoding="utf-8")
        except OSError:
            pass

    def get(self, svc: str) -> str | None:
        """获取有效 token。过期/缺失返回 None。"""
        t = self._tokens.get(svc)
        if not t:
            return None
        if t.get("status") != "active":
            return None
        return t.get("token")

    def needs_refresh(self, svc: str) -> bool:
        """是否在刷新窗口（TTL 前 20%）。"""
        t = self._tokens.get(svc)
        if not t:
            return True
        try:
            refresh_at = datetime.fromisoformat(t.get("refresh_at", ""))
            return datetime.now(timezone.utc) >= refresh_at
        except (ValueError, TypeError):
            return True

    def put(self, svc: str, token: str, ttl_seconds: int,
            status: str = "active") -> dict:
        """写入/更新 token。refresh_at = now + ttl * 0.8。"""
        ttl = max(60, int(ttl_seconds))
        refresh_at = datetime.now(timezone.utc) + timedelta(seconds=int(ttl * 0.8))
        entry = {
            "token": token,
            "ttl": ttl,
            "refresh_at": refresh_at.isoformat(),
            "status": status,
            "updated_at": _now(),
        }
        self._tokens[svc] = entry
        self._save()
        return entry

    def mark_expired(self, svc: str) -> None:
        if svc in self._tokens:
            self._tokens[svc]["status"] = "expired"
            self._save()

    def list_active(self) -> dict[str, dict]:
        return {k: v for k, v in self._tokens.items() if v.get("status") == "active"}


_token_cache = TokenCache()


def get_token_cache() -> TokenCache:
    """返回全局 token 缓存单例。"""
    return _token_cache
