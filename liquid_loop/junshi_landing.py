"""军师 20261204_02 三条候选的稳定接线层（零 LLM）。

底层原语仍在各自模块：
  - procedural_memory.ProceduralRegistry.apply_joint_edits
  - approval_ledger.estimate_confidence
  - audit.AuditChain.append_reasoning
本文件只做参数收敛与默认工作区，方便 CLI / server 复用，不复制业务逻辑。
"""
from __future__ import annotations

from pathlib import Path

from liquid_loop.procedural_memory import ProceduralRegistry
from liquid_loop.approval_ledger import estimate_confidence
from liquid_loop.audit import AuditChain


def apply_joint_edits(workspace_root: Path | str, node_edits: dict | None = None,
                      edge_edits: list | None = None) -> dict:
    return ProceduralRegistry(Path(workspace_root)).apply_joint_edits(node_edits, edge_edits)


def estimate_trajectory_confidence(trajectory) -> dict:
    return estimate_confidence(trajectory)


def append_action_grounded_reasoning(audit_path: str, context: str, action_kind: str,
                                     candidates: list[str],
                                     action_args: dict | None = None) -> dict:
    return AuditChain(audit_path).append_reasoning(
        context=context, action_kind=action_kind, candidates=candidates,
        action_args=action_args,
    )
