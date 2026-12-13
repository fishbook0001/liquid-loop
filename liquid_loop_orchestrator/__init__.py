"""liquid_loop_orchestrator — 液环编排驱动 7 缺口组件（N1-N7）。

依据《液环编排驱动设计草案.md》补齐缺口；全部 import 复用 liquid_loop 现有模块，
**不修改任何液环运行文件**（liquid_core.py / liquid_loop_5insights_api.py / liquid_loop 包内文件）。

组件对应：
  N2 contract        — 任务契约校验器（五项契约 + 三重边界 + 副作用声明）
  N4 safety          — 安全刹车装配（复用 guard.py 三红线 / should_escalate / confirm_gate / CapabilityMenu / PerceptionGate）
  N5 load_controller — 负载切换控制器（复用 auction_route / adaptive_recall）
  N3 sdd             — SDD 六阶段状态机
  N6 acceptance      — 验收门
  N7 memory_action   — memory_action 薄封装（映射 workspace_ops_* / adaptive_crystallization / hebbian_association 等）
  N1 orchestrator    — 编排核心（任务队列 + 生命周期 + 中央 assessor）

铁律：零向量、确定性规则、fail-open、可解释、不重造已有轮子。
自检：cd /Users/feixubuke/liquid-loop && python3 -m liquid_loop_orchestrator.selfcheck
"""
from .contract import TaskContract, ContractReport, validate_contract, TRIPLE_BOUNDARIES
from .safety import SafetyBrake, Escalation
from .load_controller import LoadController
from .sdd import SddDrive, SddStage
from .acceptance import AcceptanceGate, AcceptanceReport
from .memory_action import MemoryActionDispatcher, ActionResult
from .orchestrator import OrchestratorCore, OrchestratorTask, TASK_STATUS
from .progress_guard import (
    GuardAction,
    GuardReport,
    GuardRisk,
    ProgressState,
    postcheck_result,
    precheck_action,
)

# intent_plan 为子模块（模块名与包内函数别名保持分离，避免函数遮蔽子模块导致
# monkeypatch / 直接导入解析到函数对象；需要时从 liquid_loop_orchestrator.intent_plan 导入）。

__version__ = "0.1.0"
__all__ = [
    "TaskContract", "ContractReport", "validate_contract", "TRIPLE_BOUNDARIES",
    "SafetyBrake", "Escalation",
    "LoadController",
    "SddDrive", "SddStage",
    "AcceptanceGate", "AcceptanceReport",
    "MemoryActionDispatcher", "ActionResult",
    "OrchestratorCore", "OrchestratorTask", "TASK_STATUS",
    "GuardAction", "GuardReport", "GuardRisk", "ProgressState",
    "postcheck_result", "precheck_action",
]
