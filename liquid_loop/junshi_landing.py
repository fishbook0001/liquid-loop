"""军师候选稳定接线层：参数收敛与默认工作区，不复制业务逻辑。

## 输入 / 输出槽位
- 复用底层原语：ProceduralRegistry.apply_joint_edits、approval_ledger.estimate_confidence、
  AuditChain.append_reasoning、eval_governance 的 split_tasks / detect_leak / check_exempt / pair_arms。

## 现行判定条件
- 本文件只做参数收敛与默认工作区接线，供 CLI / server 复用；业务判定留在各自原语模块。

## 历史与边界依据
- junshi_doubao_20261208_03，来源 HKUDS/Game-Anything；零 LLM。
"""
from __future__ import annotations

from pathlib import Path

from liquid_loop.procedural_memory import ProceduralRegistry
from liquid_loop.approval_ledger import estimate_confidence
from liquid_loop.audit import AuditChain
from liquid_loop.eval_governance import (
    split_tasks, detect_leak, check_exempt, pair_arms,
)
from liquid_loop.intent.request_profile import profile_request as _profile_request


def apply_joint_edits(workspace_root: Path | str, node_edits: dict | None = None,
                      edge_edits: list | None = None) -> dict:
    """薄封装：委托 ProceduralRegistry.apply_joint_edits。"""
    return ProceduralRegistry(Path(workspace_root)).apply_joint_edits(node_edits, edge_edits)


def estimate_trajectory_confidence(trajectory) -> dict:
    """薄封装：委托 estimate_confidence。"""
    return estimate_confidence(trajectory)


def append_action_grounded_reasoning(audit_path: str, context: str, action_kind: str,
                                     candidates: list[str],
                                     action_args: dict | None = None) -> dict:
    """薄封装：委托 AuditChain.append_reasoning。"""
    return AuditChain(audit_path).append_reasoning(
        context=context, action_kind=action_kind, candidates=candidates,
        action_args=action_args,
    )


def split_eval_tasks(tasks, ratio: float = 0.2, seed: int = 7) -> dict:
    """评测分片：返回 train/heldout 与泄漏检查结果（有泄漏即视为分片无效）。"""
    train, held = split_tasks(tasks, ratio=ratio, seed=seed)
    return {"train": train, "heldout": held, "leaks": detect_leak(train, held)}


def gate_exempt_items(items) -> list[dict]:
    """闸门豁免核验：返回不合格的 not_applicable 项。"""
    return check_exempt(items)


def control_arm_gain(cases, run_with, run_without, metric, alpha: float = 0.05,
                     min_pairs: int = 5) -> dict:
    """无机制对照臂判决：把增益归因到被移除的机制。"""
    return pair_arms(cases, run_with, run_without, metric,
                     alpha=alpha, min_pairs=min_pairs)


def profile_request(text: str, known: dict | None = None) -> dict:
    """请求画像：九维完整性核对 + 追问上限 3；只读，不判意图类别、不生成提示词。

    对应意图引擎感知层的补充视图：缺失维度交给上游决定是否澄清，本函数不
    自行发起追问。`known` 为上游已解析出的维度（如目标工具已路由确定）。
    """
    profile = _profile_request(text, known)
    return {
        "filled": list(profile.filled),
        "missing": list(profile.missing),
        "questions": list(profile.questions),
        "complete": profile.complete,
    }
