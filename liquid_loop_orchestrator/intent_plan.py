"""N8 意图规划器 — 会话语句 → 可派发契约（L1 前置路由层）。

位置分工（与编排结论一致，避免层级重叠）：
  - ``liquid_loop.intent``：感知 / 认知 / 分析 / 保形 / 十类用户意图分类，
    回答「这句话是什么意图」。
  - ``liquid_loop_orchestrator``：契约校验、安全刹车、拍卖派发、验收、记忆动作，
    回答「任务怎么跑」。
  - 本模块：两者之间的薄适配。把分类结果映射成能力声明、授权级别、候选出价与
    澄清判定，产出 :class:`TaskContract` 交回 ``OrchestratorCore.enqueue``。
    本模块不直接执行任务、不写共享记忆、不回用户。

分层边界：
  L0 主会话：唯一对话主体与写者。
  L1 本模块：分类 + 策略映射 + 候选出价 + 澄清判定；无副作用。
  L2 执行代理：只接收有界子任务，结果结构化回传。

授权级别（auth_level）：
  read          只读查询 / 征询，不写入。
  local-write   本地写入（记忆、台账、报告）；不触不可逆删除与对外推送。
  irreversible  删除 / 覆盖 / 溶解等不可逆动作；必须人工确认。
  external      对外发送 / 推送 / 发布 / 支付；必须人工确认。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from liquid_loop.auction_route import Bid, RouteDecision, route
from liquid_loop.identity import require_agent_id
from liquid_loop.intent import conformal, evaluate_coupling_gate
from . import card_schema, intent_candidates
from .contract import TaskContract
from .premise_guard import filter_premises

# ── 分类置信度低于此值 → 交回主会话澄清（与 safety 低置信红线 0.5 对齐）──
CLARIFY_CONFIDENCE = 0.5
CLARIFY_MARGIN = 0.10
CLARIFY_ENTROPY = 0.80

# 策略表：意图标签 → (默认能力, 授权级别, 是否允许委派)
# 能力字段只是路由标签，真正的能力匹配由 AgentCard / 出价侧声明承载。
_POLICY: dict[str, tuple[str, str, bool]] = {
    "execute": ("general-execute", "local-write", True),
    "continue": ("general-execute", "local-write", True),
    "confirm": ("reasoning", "read", False),
    "correct": ("memory-governance", "local-write", True),
    "expand": ("general-execute", "local-write", True),
    "query": ("reasoning", "read", False),
    "discuss": ("reasoning", "read", False),
    "reset": ("ops", "irreversible", False),
    "meta": ("workflow-governance", "local-write", True),
    "source": ("research-ingest", "read", True),
}

# 策略元数据（只读展示 / 护栏说明）：与 _POLICY 三元组分离存放。
# 字段缺省为空串 / 空列表；不参与 label、auth_level、delegate_ok、fallback、出价或置信度裁定。
# 各稳定意图的话术边界、允许动作与禁止动作待人工口径冻结（债务 15）；冻结前保持空缺省。
_POLICY_METADATA: dict[str, dict[str, Any]] = {
    label: {
        "clarify_text": "",
        "guardrail_text": "",
        "allowed_actions": [],
        "forbidden_actions": [],
    }
    for label in _POLICY
}

_EMPTY_METADATA: dict[str, Any] = {
    "clarify_text": "",
    "guardrail_text": "",
    "allowed_actions": [],
    "forbidden_actions": [],
}


def policy_metadata(label: str) -> dict[str, Any]:
    """返回意图的话术 / 动作边界元数据只读副本。

    边界：元数据只承担展示与护栏说明；不得改变路由、授权级别、候选出价、置信度或 fallback。
    未知标签返回空缺省快照；调用方修改返回值不会泄漏回策略表。
    """
    base = _POLICY_METADATA.get(label, _EMPTY_METADATA)
    return {
        "clarify_text": str(base["clarify_text"]),
        "guardrail_text": str(base["guardrail_text"]),
        "allowed_actions": list(base["allowed_actions"]),
        "forbidden_actions": list(base["forbidden_actions"]),
    }


# P1 目标关系仲裁动作；只簿记规划结论，不反向改写策略、授权或出价。
ARB_DIRECT_ACTION = "direct_action"
ARB_DELEGATE = "delegate"
ARB_CLARIFY = "clarify"
ARB_BLOCK_CONFLICT = "block_conflict"
ARB_ATTACH_EXISTING_GOAL = "attach_existing_goal"
ARB_START_NEW_GOAL = "start_new_goal"

# P2 离线结果状态；本记录不进入训练、校准或阈值标定。
INTENT_OUTCOMES = frozenset({"executed", "clarified", "corrected", "rejected", "unknown"})


# 能力细化关键词：命中即覆盖策略默认能力（按顺序，先命中先定）。
_CAPABILITY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("junshi-research", ("调研", "搜索", "论文", "arxiv", "抖音", "视频", "报告", "research", "arxiv.org")),
    ("code-maintenance", ("代码", "调试", "审计", "重构", "脚本", "bug", "code", "debug", "review")),
    ("memory-governance", ("记忆", "锚点", "证据", "溶解", "治理", "memory", "anchor", "evidence")),
    ("ops", ("服务", "重启", "端口", "网络", "dns", "部署", "运维", "8790", "process")),
)

# 不可逆副作用关键词（与 contract.SIDE_EFFECT_KEYWORDS 口径互补，此处只做授权定级）。
_IRREVERSIBLE_WORDS = (
    "删除", "删掉", "删去", "清除", "清空", "覆盖", "格式化", "卸载", "移除", "溶解", "撤销", "抹除",
    "delete", "remove", "overwrite", "format", "dissolve",
)
# 对外动作关键词。
_EXTERNAL_WORDS = (
    "发送", "推送", "发布", "提交", "支付", "转账", "对外",
    "send", "publish", "push", "transfer", "post",
)

_LABEL_ZH: dict[str, str] = {
    "execute": "执行", "continue": "继续", "confirm": "确认",
    "correct": "纠正", "expand": "追加", "query": "询问",
    "discuss": "征询", "reset": "撤回", "meta": "元指令",
    "source": "投料",
}

# 模型不可用时的规则兜底标签（零向量、零模型，只保分类不崩）。
_RULE_FALLBACK: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("continue", ("继续", "接着", "往下", "下一步")),
    ("confirm", ("好的", "好", "接受", "批准", "确认")),
    ("correct", ("不对", "不是", "修正", "纠正", "偏差")),
    ("expand", ("补充", "另外", "追加", "拓宽", "再加")),
    ("query", ("为什么", "进度", "状态", "能不能", "什么情况", "怎么")),
    ("discuss", ("要不要", "你觉得", "可行吗", "需要吗", "如何看")),
    ("reset", ("算了", "不用了", "放弃", "停", "中止")),
    ("meta", ("打扫", "制度", "教训", "流程", "固化", "规则")),
    ("source", ("链接", "抖音", "视频", "文件", "素材", "投喂", "复制打开")),
)

# 原型相似度 OOD 阈值：matcher 可用时计算语句与原型的最大余弦相似度；
# 低于此值交回澄清。阈值无校准样本前保持 0.0（分支接通但不触发），不在此训练或调优。
OOD_MIN_SIMILARITY = 0.0

# 多意图拆分：只切规则可识别的并列从句（逗号 / 分号 / 「然后 / 另外 / 补充」等接续词），
# 不生成改写、不训练新模型；从句候选只写入上下文供裁定，不在本层压回单标签硬分类。
_CLAUSE_SPLIT_RE = re.compile(r"[，;；]|然后|另外|追加|再加|再者|同时")

# 零指代短语：必须结合 pending 开放任务判定；纯句子本身无法区分继续 / 确认 / 追加。
_CONTINUE_PHRASES = frozenset({
    "继续", "接着", "往下", "下一步", "再来", "接着来", "接着做", "继续做",
    "往下推进", "同上", "照旧", "同样",
})
_CONFIRM_PHRASES = frozenset({"好", "好的", "接受", "批准", "确认", "同意"})
_EXPAND_PHRASES = frozenset({"补充", "另外", "追加", "拓宽", "再加", "再补", "加一条", "补充一点"})
_CONTEXT_CONFIDENCE = 0.82
# 无对象的模糊动作短语：必须结合 pending 开放任务；裸句不能自动补造任务对象。
_VAGUE_TASK_OBJECT_PHRASES = frozenset({
    "帮我处理下", "帮忙处理下", "处理下", "处理一下", "弄一下", "搞定一下",
})
# ASR 文本层常见句尾语气填充词；只清理决策文本，不改写原始语句审计记录。
_ASR_TRAILING_FILLERS = "嗯呃啊哦呀呢吧"

# 粗粒度请求路径：evidence 需要上下文 / 召回；action 进入执行；ack 只确认；
# governance 处理规则、记忆或流程状态。该映射只做路由标签，不改变策略授权。
_REQUEST_ROUTE_MODES: dict[str, str] = {
    "query": "evidence",
    "discuss": "evidence",
    "source": "evidence",
    "execute": "action",
    "continue": "action",
    "expand": "action",
    "confirm": "ack",
    "correct": "governance",
    "reset": "governance",
    "meta": "governance",
}


def _request_route_mode(label: str) -> str:
    """把十类意图折叠为粗粒度处理路径；未知标签保守落 action。"""
    return _REQUEST_ROUTE_MODES.get(label, "action")


@dataclass
class IntentPlan:
    """一轮语句的规划结果：分类 + 策略 + 候选出价 + 契约。"""

    text: str
    label: str
    label_zh: str
    confidence: float
    probs: dict[str, float] = field(default_factory=dict)
    capability: str = ""
    auth_level: str = "read"
    needs_clarification: bool = False
    fallback: str = "main_direct"          # main_direct | clarify | delegate
    rationale: list[str] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)
    intent_candidates: list[dict] = field(default_factory=list)
    bids: list[Bid] = field(default_factory=list)
    route: Optional[RouteDecision] = None
    contract: Optional[TaskContract] = None
    context: dict[str, Any] = field(default_factory=dict)
    agent_id: str = ""

    def as_dict(self) -> dict:
        return {
            "text": self.text,
            "label": self.label,
            "label_zh": self.label_zh,
            "confidence": round(self.confidence, 3),
            "probs": {k: round(v, 3) for k, v in self.probs.items()},
            "capability": self.capability,
            "auth_level": self.auth_level,
            "needs_clarification": self.needs_clarification,
            "fallback": self.fallback,
            "rationale": list(self.rationale),
            "candidates": list(self.candidates),
            "intent_candidates": list(self.intent_candidates),
            "winner": self.route.winner if self.route else None,
            "agent_id": self.agent_id,
            "contract": self.contract.to_dict() if self.contract else None,
            "context": dict(self.context),
        }


@dataclass(frozen=True)
class PlanArbitration:
    """目标关系与规划 fallback 的确定性仲裁簿记结果。"""

    action: str
    goal_id: str
    attach: bool
    relation: str
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "goal_id": self.goal_id,
            "attach": self.attach,
            "relation": self.relation,
            "reasons": list(self.reasons),
        }


def arbitrate_plan(plan_obj: IntentPlan, goal_relation: Optional[dict[str, Any]] = None) -> PlanArbitration:
    """按目标关系生成仲裁动作；不修改 plan_obj 的标签、授权、出价或 fallback。

    ``conflict`` 只阻断挂接到旧目标；既有澄清、授权与派发闸门仍由规划层原规则负责。
    """
    relation_data = goal_relation or {}
    relation = str(relation_data.get("relation") or "")
    goal_id = str(relation_data.get("goal_id") or "")
    reasons: list[str] = []

    if relation == "conflict":
        action = ARB_BLOCK_CONFLICT
        attach = False
        reasons.append("goal_conflict")
    elif relation in ("continuation", "strengthen"):
        action = ARB_ATTACH_EXISTING_GOAL
        attach = True
        reasons.append(f"goal_{relation}")
    elif relation == "new_goal":
        action = ARB_START_NEW_GOAL
        attach = False
        reasons.append("goal_new_goal")
    else:
        attach = False
        if plan_obj.needs_clarification:
            action = ARB_CLARIFY
        elif plan_obj.fallback == "delegate":
            action = ARB_DELEGATE
        else:
            action = ARB_DIRECT_ACTION
        reasons.append("no_goal_relation")

    if plan_obj.needs_clarification:
        reasons.append("clarification_required")

    return PlanArbitration(
        action=action,
        goal_id=goal_id,
        attach=attach,
        relation=relation,
        reasons=tuple(reasons),
    )


def build_intent_outcome(
    plan_obj: IntentPlan,
    outcome: str,
    note: str = "",
) -> dict[str, Any]:
    """生成离线意图结果记录；仅审计簿记，不接训练、校准或阈值调整。"""
    normalized = str(outcome or "unknown")
    if normalized not in INTENT_OUTCOMES:
        normalized = "unknown"
    relation = plan_obj.context.get("goal_relation") or {}
    return {
        "record_kind": "intent_outcome",
        "outcome": normalized,
        "note": str(note or ""),
        "label": plan_obj.label,
        "confidence": round(float(plan_obj.confidence), 3),
        "capability": plan_obj.capability,
        "auth_level": plan_obj.auth_level,
        "fallback": plan_obj.fallback,
        "route_mode": str(plan_obj.context.get("route_mode") or ""),
        "goal_id": str(relation.get("goal_id") or ""),
        "goal_relation": str(relation.get("relation") or ""),
        "external_sample": False,
        "train_eligible": False,
        "offline_only": True,
    }


def _context_snapshot(context: Any) -> dict[str, Any]:
    """抽取有界上下文：pending 是强任务状态，recent 仅作能力匹配参考。"""
    if context is None:
        return {"target": "", "pending": [], "recent": ""}
    pending = list(getattr(context, "pending", None) or [])
    turns = list(getattr(context, "turns", None) or [])
    recent = ""
    if turns:
        recent = str(getattr(turns[-1], "text", ""))[:120]
    return {
        "target": str(pending[0]) if pending else "",
        "pending": [str(item) for item in pending[:3]],
        "recent": recent,
    }


def _state_list(state: Any, name: str) -> list[Any]:
    value = getattr(state, name, None) if state is not None else None
    if isinstance(value, dict):
        return list(value.values())
    return list(value or [])


def _node_causal(node: Any) -> dict[str, list[str]]:
    causal = node.get("causal") if isinstance(node, dict) else getattr(node, "causal", None)
    if not isinstance(causal, dict):
        return {}
    return {
        str(edge): [str(node_id) for node_id in ids]
        for edge, ids in causal.items()
        if isinstance(ids, list)
    }


def _relation_dict(rel: Any) -> dict[str, Any]:
    if isinstance(rel, dict):
        return {
            "source_id": str(rel.get("source_id") or ""),
            "target_id": str(rel.get("target_id") or ""),
            "relation_type": str(rel.get("relation_type") or "relates_to"),
            "weight": float(rel.get("weight", 1.0)),
        }
    return {
        "source_id": str(getattr(rel, "source_id", "") or ""),
        "target_id": str(getattr(rel, "target_id", "") or ""),
        "relation_type": str(getattr(rel, "relation_type", "relates_to")),
        "weight": float(getattr(rel, "weight", 1.0)),
    }


def _state_conflicts(state: Any) -> list[dict[str, str]]:
    """只读登记既有冲突；冲突不进入置信、候选排序或前提打分。"""
    conflicts: list[dict[str, str]] = []
    for item in _state_list(state, "conflicts"):
        if isinstance(item, dict):
            conflicts.append(
                {
                    "anchor_a": str(item.get("anchor_a") or ""),
                    "anchor_b": str(item.get("anchor_b") or ""),
                    "description": str(item.get("description") or ""),
                }
            )
        else:
            conflicts.append(
                {
                    "anchor_a": str(getattr(item, "anchor_a", "") or ""),
                    "anchor_b": str(getattr(item, "anchor_b", "") or ""),
                    "description": str(getattr(item, "description", "") or ""),
                }
            )
    return conflicts


def _causal_anchor_snapshot(state: Any) -> dict[str, Any]:
    """只读抽取现有因果 / 关系 / 前提锚点；不写记忆，不参与标签裁定。"""
    empty = {
        "available": False,
        "premises": {"retained": 0, "excluded": []},
        "relation_types": {},
        "causal_edge_types": {},
        "relations": [],
        "conflicts": [],
    }
    if state is None:
        return empty

    evidences = _state_list(state, "evidences")
    unresolved = getattr(state, "unresolved_ids", None)
    premise = filter_premises(evidences, unresolved_ids=unresolved)
    relations = [_relation_dict(rel) for rel in _state_list(state, "relations")]
    conflicts = _state_conflicts(state)

    relation_types: dict[str, int] = {}
    for rel in relations:
        rtype = rel["relation_type"].lower()
        relation_types[rtype] = relation_types.get(rtype, 0) + 1

    causal_edge_types: dict[str, int] = {}
    for node in _state_list(state, "anchors") + evidences + _state_list(state, "memories"):
        for edge, ids in _node_causal(node).items():
            if ids:
                causal_edge_types[edge] = causal_edge_types.get(edge, 0) + 1

    return {
        "available": True,
        "premises": {"retained": len(premise.retained), "excluded": list(premise.excluded)},
        "relation_types": relation_types,
        "causal_edge_types": causal_edge_types,
        "relations": relations,
        "conflicts": conflicts,
    }


def _rule_fallback_label(text: str) -> tuple[str, float, dict[str, float]]:
    """语义分类不可用时的关键词兜底；置信度记 0.0，调用方不得据此自动委派。"""
    for label, words in _RULE_FALLBACK:
        if any(w in text for w in words):
            return label, 0.0, {label: 0.0}
    return "execute", 0.0, {"execute": 0.0}


def _ambiguity_metrics(probs: dict[str, float]) -> dict[str, float]:
    vals = sorted((float(v) for k, v in probs.items() if not k.startswith("_")), reverse=True)
    if not vals:
        return {"top1": 0.0, "top2": 0.0, "margin": 0.0, "entropy": 0.0}
    top1, top2 = vals[0], vals[1] if len(vals) > 1 else 0.0
    if len(vals) <= 1:
        entropy = 0.0
    else:
        entropy = -sum(p * math.log(p) for p in vals if p > 0) / math.log(len(vals))
    return {"top1": top1, "top2": top2, "margin": top1 - top2, "entropy": entropy}


def _ambiguity_clarification(probs: dict[str, float]) -> bool:
    metrics = _ambiguity_metrics(probs)
    return metrics["margin"] < CLARIFY_MARGIN or metrics["entropy"] >= CLARIFY_ENTROPY


def classify_turn(
    text: str,
    matcher: Any = None,
    context: Any = None,
) -> tuple[str, float, dict[str, float]]:
    """十类意图分类。模型 / 匹配池不可用时降级为规则兜底，不抛断编排。

    pending 开放任务是强上下文证据；零指代短语先按上下文状态定类，再交语义分类。
    """
    raw = (text or "").strip()
    snapshot = _context_snapshot(context)
    target = snapshot["target"]
    if not raw:
        return "query", 0.0, {"query": 0.0}
    if target:
        if raw in _CONTINUE_PHRASES:
            return "continue", _CONTEXT_CONFIDENCE, {"continue": _CONTEXT_CONFIDENCE}
        if raw in _CONFIRM_PHRASES:
            return "confirm", _CONTEXT_CONFIDENCE, {"confirm": _CONTEXT_CONFIDENCE}
        if raw in _EXPAND_PHRASES:
            return "expand", _CONTEXT_CONFIDENCE, {"expand": _CONTEXT_CONFIDENCE}
    try:
        from liquid_loop.intent import userintent

        probs = userintent.classify(raw, matcher=matcher)
        if not probs:
            return _rule_fallback_label(raw)
        label = max(probs, key=lambda k: probs[k])
        return label, float(probs[label]), dict(probs)
    except (ImportError, FileNotFoundError, OSError, RuntimeError, ValueError) as exc:
        label, conf, probs = _rule_fallback_label(raw)
        return label, conf, {**probs, "_degraded": type(exc).__name__}


def _split_clauses(text: str) -> list[str]:
    """规则并列从句拆分。只切边界连接词与分隔符；空段丢弃，不做语义改写。"""
    raw = (text or "").strip()
    if not raw:
        return []
    parts = [seg.strip() for seg in _CLAUSE_SPLIT_RE.split(raw) if seg and seg.strip()]
    return parts or [raw]


def _refine_capability(text: str, context_target: str, base: str) -> str:
    combined = f"{text} {context_target}"
    for capability, words in _CAPABILITY_RULES:
        if any(w in combined for w in words):
            return capability
    return base


def _escalate_auth(text: str, context_target: str, base: str) -> str:
    """授权升级只认当前语句的副作用动词；pending 目标只提供任务对象与能力。

    继续 / 确认类短语继承待办对象时，不应把待办标题里的“删除 / 推送”自动
    升级成不可逆或对外授权；副作用必须由当前语句显式表达后再澄清拦截。
    """
    if any(w in text for w in _IRREVERSIBLE_WORDS):
        return "irreversible"
    if any(w in text for w in _EXTERNAL_WORDS):
        return "external"
    return base


def _normalize_asr_text(text: str) -> str:
    """清理 ASR 文本层的空白与句尾填充词；不做同音词猜测，也不接入音频链路。"""
    raw = re.sub(r"\s+", "", text or "").strip()
    return re.sub(rf"[{_ASR_TRAILING_FILLERS}]+$", "", raw).strip()


def _missing_task_object(text: str, target: str) -> bool:
    """裸句缺少可执行对象时返回 True；pending 目标存在时不补造或覆盖对象。"""
    return bool(not target and text in _VAGUE_TASK_OBJECT_PHRASES)


def _normalize_feedback(feedback: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """把外部反馈整理为隔离簿记；不赋予训练样本资格。"""

    if feedback is None:
        return None
    if not isinstance(feedback, dict):
        raise TypeError("feedback 必须是 dict")
    kind = str(feedback.get("kind") or "unknown")
    if kind not in ("reject", "correct", "supplement"):
        kind = "unknown"
    return {
        "kind": kind,
        "rejected_label": str(feedback.get("rejected_label") or ""),
        "note": str(feedback.get("note") or ""),
        "external_sample": False,
        "train_eligible": False,
    }


def _principle_layer_snapshot(
    target: str,
    missing_task_object: bool,
    premise_report: Optional[dict[str, Any]],
    feedback_record: Optional[dict[str, Any]],
    goal_relation: Optional[dict[str, Any]],
) -> dict[str, Any]:
    """第一性原理五层约束只读快照；不改变标签、授权、出价、fallback 或概率排序。

    - goal：长期目标与挂接关系，来自 goal_relation 簿记；
    - context：pending 对象与缺失对象标记；
    - boundary：授权级别由调用方策略表生成，这里只记录是否处于受限动作；
    - evidence：前提保留 / 排除快照；
    - feedback：隔离反馈簿记，不进入训练、校准或阈值流。
    """
    report = premise_report or {}
    premises = report.get("premises") if isinstance(report, dict) else {}
    relation = goal_relation or {}
    feedback = feedback_record or {}
    return {
        "goal": {
            "relation": str(relation.get("relation") or ""),
            "goal_id": str(relation.get("goal_id") or ""),
            "attached": bool(relation.get("attached", False)),
        },
        "context": {
            "target": str(target or ""),
            "missing_task_object": bool(missing_task_object),
        },
        "boundary": {
            "restricted_auth": False,
            "human_confirmation_required": False,
        },
        "evidence": {
            "available": bool(report.get("available", False)),
            "premises": {
                "retained": int(premises.get("retained") or 0),
                "excluded": list(premises.get("excluded") or []),
            },
        },
        "feedback": {
            "recorded": bool(feedback),
            "kind": str(feedback.get("kind") or ""),
            "train_eligible": bool(feedback.get("train_eligible", False)),
            "external_sample": bool(feedback.get("external_sample", False)),
        },
    }


def _resolved_references(context: Any, text: str) -> list[dict[str, Any]]:
    """只读记录上下文解指结果；弱推断保持弱标记，不提升为强对象。"""

    if context is None:
        return []
    try:
        from liquid_loop.intent.perception import perceive_turn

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


def _card_blob(card: dict) -> str:
    """把卡片能力字段拼成可匹配文本；兼容 memory 侧 capabilities 与 core skills 两种 schema。"""
    parts: list[str] = []
    parts.extend(str(x) for x in card.get("capabilities") or [])
    skills = card.get("skills") or []
    for s in skills:
        if isinstance(s, dict):
            parts.append(str(s.get("name") or s.get("id") or ""))
        else:
            parts.append(str(s))
    parts.append(str(card.get("role") or ""))
    return " ".join(p for p in parts if p)


# 能力标签 → 中文/通用别名。真实卡片以中文能力声明为主，英文标签不能直接子串匹配；
# 空别名表表示通用能力，卡片只要有非空声明即视为可承接。
_CAPABILITY_ALIASES: dict[str, tuple[str, ...]] = {
    "junshi-research": ("调研", "蒸馏", "报告", "research", "arxiv"),
    "code-maintenance": ("代码", "调试", "审计", "重构", "coding", "debug", "review"),
    "memory-governance": ("记忆", "锚点", "证据", "治理", "memory", "anchor"),
    "ops": ("服务", "重启", "网络", "部署", "运维", "process"),
    "workflow-governance": ("流程", "制度", "规则", "workflow"),
    "research-ingest": ("素材", "链接", "视频", "文件", "投料", "source"),
}


def _cards_to_bids(cards: Optional[list[dict]], capability: str,
                   confidence: float) -> tuple[list[Bid], list[dict]]:
    """卡片 → 拍卖出价。只出能力匹配的卡片；未匹配卡片留给拍卖全池兜底，不在此硬塞。"""
    bids: list[Bid] = []
    candidates: list[dict] = []
    aliases = _CAPABILITY_ALIASES.get(capability, ())
    for card in cards or []:
        agent_id = str(card.get("agent_id") or card.get("name") or "")
        if not agent_id:
            continue
        blob = _card_blob(card)
        if aliases:
            matched = any(a in blob for a in aliases)
        else:
            matched = bool(blob)
        reason = f"capability={capability}" + ("; matched" if matched else "; unmatched")
        if not matched:
            continue
        schema_report = card_schema.validate_card_schema(card)
        if not schema_report.ok:
            continue
        eligible_actions = card_schema.eligible_actions(card, capability)
        bid = Bid(
            agent_id=agent_id,
            declared_capability=capability,
            confidence=confidence,
            bid_value=confidence,
            trust_level=int(card.get("trust_level", 2)),
            metadata={
                "card_version": card.get("card_version", ""),
                "reason": reason,
                "eligible_actions": eligible_actions,
                "schema_invalid_fields": list(schema_report.invalid_fields),
            },
        )
        bids.append(bid)
        candidates.append({
            "agent_id": agent_id,
            "confidence": confidence,
            "reason": reason,
            "eligible_actions": eligible_actions,
        })
    return bids, candidates


def _conformal_decision(probs: dict[str, float], qhat: Optional[float]) -> dict[str, Any]:
    """CICC 式预测集合接入规划层。

    口径：
      - 未传 qhat（无校准集 / 样本不足）→ status=uncalibrated，退回 margin/熵兜底，
        不生成集合、不做保形裁定。
      - 空集合 / 多候选 → ask（澄清）；单候选 → act。
      - conformal.decide 的 reject 在规划层降级为 ask：本层不做静默硬拒识，
        集合过大同样交回主会话澄清。
    """
    if qhat is None:
        return {"status": "uncalibrated"}
    clean = {k: v for k, v in probs.items() if not k.startswith("_")}
    try:
        pred_set = conformal.predict_set(clean, qhat)
        raw = conformal.decide(pred_set)
    except (TypeError, ValueError, KeyError):
        return {"status": "error", "decision": "ask"}
    decision = "ask" if raw == "reject" else raw
    return {"status": "calibrated", "set": list(pred_set), "decision": decision, "raw": raw}


def plan(
    text: str,
    cards: Optional[list[dict]] = None,
    matcher: Any = None,
    *,
    context: Any = None,
    state: Any = None,
    qhat: Optional[float] = None,
    build_contract: bool = True,
    agent_id: str = "",
    feedback: Optional[dict[str, Any]] = None,
    goal_relation: Optional[dict[str, Any]] = None,
) -> IntentPlan:
    """一轮语句 → IntentPlan。纯函数式编排，不触碰运行时状态。

    Args:
        text: 用户原始语句。
        cards: 可选代理卡片字典列表（memory schema 或 core AgentCard dict 均可）。
        matcher: 可选语义匹配器；缺省由 intent 包惰性池提供。
        context: 可选对话上下文；pending 开放任务用于零指代短语定类。
        state: 可选工作状态；只读抽取因果边、关系边与前提过滤审计信息。
        qhat: 保形预测校准分位数；None 表示无校准集，保形集合不启用。
        build_contract: 是否同时产出 TaskContract；False 时只给规划与出价。
        agent_id: 规划调用方身份；显式传入并通过液环身份闸校验。
        feedback: 可选外部反馈簿记；隔离保存，不进入训练、校准或阈值标定。
        goal_relation: 可选目标关系簿记；只进入仲裁与审计上下文，不改写分类或授权。
    """
    who = require_agent_id(agent_id, where="intent_plan")
    raw = (text or "").strip()
    decision_text = _normalize_asr_text(raw)
    feedback_record = _normalize_feedback(feedback)
    snapshot = _context_snapshot(context)
    target = snapshot["target"]
    missing_task_object = _missing_task_object(decision_text, target)
    label, confidence, probs = classify_turn(decision_text, matcher=matcher, context=context)
    base_capability, base_auth, delegate_ok = _POLICY.get(label, ("general-execute", "local-write", True))
    capability = _refine_capability(decision_text, target, base_capability)
    auth_level = _escalate_auth(decision_text, target, base_auth)

    rationale: list[str] = [f"intent={label}", f"auth={auth_level}", f"capability={capability}"]
    if target:
        rationale.append(f"context_target={target}")
    if "_degraded" in probs:
        rationale.append(f"classifier_degraded:{probs['_degraded']}")

    ambiguity = _ambiguity_metrics(probs)
    ambiguous = _ambiguity_clarification(probs)
    coupling_gate = evaluate_coupling_gate(decision_text, label, context)
    conformal_decision = _conformal_decision(probs, qhat)
    conformal_ask = conformal_decision.get("decision") == "ask"

    ood: dict[str, Any] = {}
    if matcher is not None:
        try:
            from liquid_loop.intent import userintent

            sims = userintent.prototype_similarity(decision_text, matcher)
            top_label = max(sims, key=lambda k: sims[k])
            ood = {
                "top_label": top_label,
                "max_similarity": sims[top_label],
                "scores": {k: round(float(v), 4) for k, v in sims.items()},
            }
        except (ImportError, FileNotFoundError, OSError, RuntimeError, ValueError) as exc:
            ood = {"error": type(exc).__name__}
    ood_low = ood.get("max_similarity", 1.0) < OOD_MIN_SIMILARITY

    needs_clarification = (
        confidence < CLARIFY_CONFIDENCE
        or auth_level in ("irreversible", "external")
        or ambiguous
        or conformal_ask
        or ood_low
        or missing_task_object
        or coupling_gate["clarify_required"]
    )
    if label == "reset":
        needs_clarification = True
    if needs_clarification:
        reasons = []
        if confidence < CLARIFY_CONFIDENCE:
            reasons.append("low_confidence")
        if auth_level in ("irreversible", "external"):
            reasons.append("irreversible_or_external")
        if label == "reset":
            reasons.append("reset")
        if ambiguous:
            reasons.append("margin_or_entropy")
        if conformal_ask:
            reasons.append("conformal_set")
        if ood_low:
            reasons.append("ood_similarity")
        if missing_task_object:
            reasons.append("missing_task_object")
        if coupling_gate["clarify_required"]:
            reasons.append("coupling_gate:" + str(coupling_gate["block_reason"] or "context_required"))
        rationale.append("clarify:" + ",".join(reasons))
    if ambiguous:
        rationale.append(
            f"ambiguity:margin={ambiguity['margin']:.3f};entropy={ambiguity['entropy']:.3f}"
        )

    causal_anchors = _causal_anchor_snapshot(state)
    intent_candidate_objs = intent_candidates.build_intent_candidates(
        probs=probs,
        policy=_POLICY,
        route_modes=_REQUEST_ROUTE_MODES,
        label_zh=_LABEL_ZH,
        target=target,
        premise_report=causal_anchors,
    )
    intent_candidate_dicts = [item.to_dict() for item in intent_candidate_objs]
    resolved_references = _resolved_references(context, decision_text)

    recorded_relation = dict(goal_relation or {})
    bids, candidates = _cards_to_bids(cards, capability, confidence)

    route_decision: Optional[RouteDecision] = None
    if bids:
        route_decision = route(
            task_state={"difficulty": 1.0, "required_capability": capability},
            bids=bids,
        )
        if route_decision.winner:
            rationale.append(f"winner={route_decision.winner}")

    if needs_clarification:
        fallback = "clarify"
    elif bids and delegate_ok:
        fallback = "delegate"
    else:
        fallback = "main_direct"

    plan_obj = IntentPlan(
        text=raw,
        label=label,
        label_zh=_LABEL_ZH.get(label, label),
        confidence=confidence,
        probs={k: v for k, v in probs.items() if k != "_degraded"},
        capability=capability,
        auth_level=auth_level,
        needs_clarification=needs_clarification,
        fallback=fallback,
        rationale=rationale,
        candidates=candidates,
        intent_candidates=intent_candidate_dicts,
        bids=bids,
        route=route_decision,
        context=snapshot,
        agent_id=who,
    )
    plan_obj.context["route_mode"] = _request_route_mode(label)
    plan_obj.context["ambiguity"] = ambiguity
    plan_obj.context["conformal"] = conformal_decision
    plan_obj.context["ood"] = ood
    plan_obj.context["causal_anchors"] = causal_anchors
    plan_obj.context["missing_task_object"] = missing_task_object
    plan_obj.context["coupling_gate"] = coupling_gate
    plan_obj.context["intent_candidates"] = intent_candidate_dicts
    plan_obj.context["principle_layers"] = _principle_layer_snapshot(
        target=target,
        missing_task_object=missing_task_object,
        premise_report=causal_anchors,
        feedback_record=feedback_record,
        goal_relation=recorded_relation,
    )
    plan_obj.context["resolved_references"] = resolved_references
    if feedback_record is not None:
        plan_obj.context["feedback"] = feedback_record
    plan_obj.context["agent_id"] = who
    clauses = _split_clauses(decision_text)
    if len(clauses) > 1:
        plan_obj.context["clauses"] = clauses
    arbitration = arbitrate_plan(plan_obj, recorded_relation).to_dict()
    relation = recorded_relation
    plan_obj.context["goal_relation"] = recorded_relation
    plan_obj.context["arbitration"] = arbitration
    plan_obj.context["principle_layers"]["goal"] = {
        "relation": str(relation.get("relation") or ""),
        "goal_id": str(relation.get("goal_id") or ""),
        "attached": bool(arbitration["attach"]),
    }
    plan_obj.context["principle_layers"]["boundary"] = {
        "restricted_auth": auth_level in ("irreversible", "external"),
        "human_confirmation_required": auth_level in ("irreversible", "external"),
    }
    if arbitration["action"] == ARB_BLOCK_CONFLICT:
        plan_obj.needs_clarification = True
        plan_obj.fallback = "clarify"
        plan_obj.rationale.append("goal_conflict_blocked")

    if build_contract:
        if target:
            context_inputs = [f"上文任务：{target}"]
        elif missing_task_object:
            context_inputs = ["缺少处理对象：当前语句与 pending 均未声明任务对象"]
        else:
            context_inputs = []
        plan_obj.contract = to_contract(plan_obj, inputs=context_inputs)
    return plan_obj


def _default_acceptance(auth_level: str) -> list[str]:
    """规划任务缺省验收规则：read 只要求结果非空；local-write 额外要求内容达标长度。"""
    if auth_level == "local-write":
        return ["truthy", "length>=10"]
    return ["truthy"]


def to_contract(
    plan_obj: IntentPlan,
    *,
    goal: Optional[str] = None,
    inputs: Optional[list[str]] = None,
    acceptance: Optional[list[str]] = None,
) -> TaskContract:
    """把规划结果落成 TaskContract；边界与停止条件按授权级别生成。"""
    boundaries: list[str] = []
    if plan_obj.auth_level == "read":
        boundaries.append("只读：不写入共享记忆与台账")
    elif plan_obj.auth_level == "local-write":
        # 措辞避开 SIDE_EFFECT_KEYWORDS 原词：边界文本不得自身触发副作用未声明拦截
        boundaries.append("本地写入限于记忆 / 台账 / 报告；不做不可逆清理；不触达对外渠道")
    elif plan_obj.auth_level in ("irreversible", "external"):
        boundaries.append("须人工确认后执行；未确认前不触达副作用")

    stop: list[str] = []
    side_hit = any(w in plan_obj.text for w in _IRREVERSIBLE_WORDS + _EXTERNAL_WORDS)
    if side_hit:
        stop.append("命中删除/删掉/删去/覆盖/发送/支付等副作用关键词即停止，交回人工确认")

    metadata = {
        "required_capability": plan_obj.capability,
        "auth_level": plan_obj.auth_level,
        "intent_label": plan_obj.label,
        "intent_confidence": round(plan_obj.confidence, 3),
        "fallback": plan_obj.fallback,
        "context_target": plan_obj.context.get("target", ""),
        "context_pending": list(plan_obj.context.get("pending", [])),
        "missing_task_object": bool(plan_obj.context.get("missing_task_object", False)),
        "intent_candidate_count": len(plan_obj.intent_candidates),
        "top_intent_candidate": plan_obj.label,
        "resolved_reference_count": len(plan_obj.context.get("resolved_references", [])),
        "feedback": plan_obj.context.get("feedback"),
        "agent_id": plan_obj.agent_id,
    }
    return TaskContract(
        goal=(goal or plan_obj.text)[:500],
        inputs=list(inputs or []),
        boundaries=boundaries,
        acceptance=list(acceptance) if acceptance else _default_acceptance(plan_obj.auth_level),
        stop=stop,
        boundary_kind=["capability"] * len(boundaries),
        metadata=metadata,
    )
