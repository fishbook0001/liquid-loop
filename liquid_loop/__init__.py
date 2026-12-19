"""Liquid Loop 工作区认知运行时 v2.5.6：禁向量活态液态神经网络。

## 输入 / 输出槽位
- 包级导出 workspace 状态、记忆、审计、熵度量、自旋转、重加权、压缩、召回管线等符号；版本号 __version__。

## 现行判定条件
- 禁向量：一致性判定走精确字符串匹配，不走余弦；运行时机制以各导出模块实现为准。

## 历史与边界依据
- v2.5.6 能力面：成核门槛 / 反证轨 / 老化回收 / 原理优先成核 / 因果演化 / 软取代 supersede / 治理查询 / 程序性记忆 / PerceptionGate / 分级存储归档 / 拍卖路由 / 桶队信用 / per-agent 成本计量 / 熵分项降级 / 本体化（锚点类型 / 关系公理 / 描述逻辑推理 / MCP 绑定 / 小时级自演化）/ 记忆治理三层分离 / 召回管线 / 上下文预算 / 双路召回归因 / 两段式召回 / 自适应 A-B 符号检验 / 记忆授权闸门 / 范围审计 / 有界重规划 / FreeHand 运行时 / 每轮计量硬止损 / ASR 离线训练候选隔离 / 四层护栏（入模扫描 / 审批闸 / 结果隔离 / 输出脱敏）。
"""
__version__ = "2.5.6"

from .workspace import (
    WorkspaceState, Anchor, Evidence, Memory, Conflict,
    AuditChain, CPERegularizer, SelfRefineEngine, WorkingMemoryItem,
)
from .storage import load, save, locked_state, StateRegressionGuardError
from .entropy import calculate, calculate_detail, calculate as calculate_entropy
from .selfspin import LiquidSelfSpin
from .liquid_reweight import LiquidReweight
from .context_compress import ExtractiveCondenser, compress_context, CondenseReport, structured_note
from .failure_pair_audit import (
    audit_failure_pair,
    local_failure_pair_audit,
    LOCAL_MODULE_ID as FAILURE_PAIR_AUDIT_MODULE_ID,
    LOCAL_MECHANISM_ID as FAILURE_PAIR_AUDIT_MECHANISM_ID,
    LOCAL_DISPLAY_NAME as FAILURE_PAIR_AUDIT_DISPLAY_NAME,
    LOCAL_NICKNAME as FAILURE_PAIR_AUDIT_NICKNAME,
    UPSTREAM_SOURCE as FAILURE_PAIR_AUDIT_UPSTREAM_SOURCE,
)
from .self_eval import consensus_self_check, diverg_beta, majority_vote, u_opsd_step
from .recall_filter import recall_content_filter, content_aware_filter, cosine_dict
from .procedural_memory import (
    ProceduralMemory, ProceduralRegistry, procmem_recall, procmem_admit,
)
# 蒸馏落地的公共原语（零侵入，供 cli / server / agent loop 接入）
from .guard import (
    should_escalate, confirm_gate, confirm_gate_with_ledger, CapabilityMenu, PerceptionGate,
    scan_inbound,
)
from .approval_ledger import (  # 审批决策账本（蒸馏 LoopForge #09，2026-12-03）
    ApprovalLedger, ApprovalRecord, ApprovalError, ApprovalDenied, StaleApproval,
    estimate_confidence,
)
from .dsh_reversible import ReversibleRegistry  # 可逆副作用底座（蒸馏 DeepSeek Harness #204，2026-08-28 接活）
from .tool_self_report import ToolDef, ToolRegistry, get_registry  # 工具自述 + 三动作面 manifest（蒸馏 RoboAgentLab 2026-12-02）
from .local_controlled_tool_dispatcher import (  # 液环本地受控工具调度器
    LocalControlledToolDispatcher,
    LocalGenericToolAdapter,
    GenericAgentAdapter,
    LOCAL_CONTROLLED_TOOL_MAP,
    LOCAL_GENERIC_TOOL_MAP,
    GENERIC_AGENT_TOOL_MAP,
    build_local_controlled_tool_registry,
    build_local_generic_tool_registry,
    build_generic_agent_registry,
    LOCAL_MODULE_ID as CONTROLLED_TOOL_DISPATCHER_MODULE_ID,
    LOCAL_MECHANISM_ID as CONTROLLED_TOOL_DISPATCHER_MECHANISM_ID,
    LOCAL_DISPLAY_NAME as CONTROLLED_TOOL_DISPATCHER_DISPLAY_NAME,
    LOCAL_NICKNAME as CONTROLLED_TOOL_DISPATCHER_NICKNAME,
    UPSTREAM_SOURCE as CONTROLLED_TOOL_DISPATCHER_UPSTREAM_SOURCE,
)
from .async_context_router import (  # 异步双流上下文路由（蒸馏 AHA-WAM #d922，2026-12-03）
    AsyncContextRouter, PlanFrame, RoutedContext, phase_offset,
)
from .replay_plan import (  # 确定性重放计划（蒸馏 RoboAgentLab 2026-12-02）
    ReplayPlan, ReplayStep, ReplayAnchorMismatch, ReplayPlanError,
    build_plan, check_anchors, run_replay,
)
from .idle_anticipator import Candidate, generate_candidates  # 空闲预判候选生成（蒸馏 ProAct 2026-12-02）
from .incremental_acquisition import (  # 覆盖感知增量获取（蒸馏 ProAct 2026-12-02）
    # 本模块的 Evidence 是「采集证据」（url/summary），与包级 Evidence（证据链节点：
    # anchor_id/content/weight/quality，来自 workspace_models）同名不同义。
    # 必须别名导出，否则包级 Evidence 会被静默遮蔽（F811 / 接口契约漂移）。
    AcquisitionPlan, Artifact, Evidence as AcquisitionEvidence, InsufficientEvidence,
    build_artifact, plan_acquisition,
)
from .delivery_gate import (  # 效用感知三档交付（蒸馏 ProAct 2026-12-02）
    DeliveryDecision, DeliveryWindow, decide as delivery_decide, push_score,
)
from .editable_context import (  # 可编辑上下文镜像（蒸馏 CLM 2026-12-02）
    ContextMirror, ContextParseError, mirror_context, reconcile,
)
from .context_edit_gate import (  # 上下文编辑 fit/shrink 门（蒸馏 CLM 2026-12-02）
    EditDecision, apply_edit, counts_as_real_edit,
)
from .context_cost import (  # 前缀复用 FLOPs 口径（蒸馏 CLM 2026-12-02）
    CostReport, ModelConstants, prefix_reuse_flops,
)
from .auction_route import route, Bid, RouteDecision  # 拍卖路由原语（蒸馏 DeepMind 2610.22201，2026-10-21 接活 v390-DC1）
from .bucket_brigade_credit import assign_credit, Contribution  # 信用分配原语（蒸馏 2610.22201+2610.22322，2026-10-21 接活 v390-DC2）
from .cost_meter import CostMeter, Usage  # per-agent 成本/令牌计量 + 会话缓存亲和（蒸馏 magpie v392，2026-10-21 接活）
from .session import SessionState, mark_abort, recover, save_session, load_session
from .recall_filter import adaptive_recall
from .multihop_expansion import expand_multihop_evidence
from .rar import RARIndex, build_or_cache  # 公共检索 API（原 workspace 局部 import）
# TTL 回收入口：evict_expired 是 WorkspaceState 实例方法（见 workspace.py:254），
# 已随 WorkspaceState 一并导出；cli.prune 经 state.evict_expired() 调用。

# 5大洞察工程落地（2026-09-02 基于自主学习D527-D546批次蒸馏提炼）
from .generative_recall import GenerativeRecall, generative_recall  # 洞察一：生成式记忆检索
from .hebbian_association import HebbianAssociation, update_hebbian_associations  # 洞察二：赫布关联引擎
from .regeneration_metrics import RegenerationMetrics, check_regeneration_health  # 洞察三：记忆再生抗衰
from .dual_engine_monitor import DualEngineMonitor, dual_engine_monitor_decision  # 洞察四：双引擎监控
# 洞察五：LNN设计原则文档见 docs/LNN_DESIGN_PRINCIPLES.md
