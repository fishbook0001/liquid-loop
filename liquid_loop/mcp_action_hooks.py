"""liquid_loop/mcp_action_hooks.py — v2.4 本体化 Phase3：MCP 工具动作绑定。
基于锚点模式匹配动态触发 MCP 工具链，实现"本体→行动"闭环。

三钩子：
- pre_add(anchor, evidence)：evidence_add 前钩，可修改/拦截/补全
- post_update(anchor, evidence)：evidence_add 后钩，可触发后续动作链
- on_query(anchor, query)：recall 查询时钩，可动态选择工具链

动作注册表：pattern → action_chain（list of MCP tool names to call）

零破坏性：钩子仅在注册时生效，不修改现有 MCP tool 实现。
"""
from __future__ import print_function

import datetime
import re
from liquid_loop.workspace import Anchor, Evidence


# ── 动作注册表 ────────────────────────────────────────────────
# 每条规则：pattern(锚点名正则或类型匹配) → action_chain(要触发的 MCP 工具列表)
# 实际 MCP 工具名对应 liquid_loop/cli.py 注册的命令名

ACTION_CHAINS = {
    # 当 lc* 系列锚点有新证据添加时 → 自动触发 cpe-check + snapshot
    r"lc\d+_.*": ["cpe-check", "snapshot"],
    # 当军师调研相关锚点有新证据时 → cpe-check + relation-list (检查关系一致性)
    r".*junshi.*|.*军师.*": ["cpe-check", "relation-list"],
    # 当 DL 推理机触发新 relation 建议 → 自动写入
    r".*ontology.*|.*reasoning.*": ["relation-add", "snapshot"],
    # 自演化 hook：高活跃度 anchor → 触发 anchor-lifecycle-sweep
    r".*": ["anchor-lifecycle-monitor"],  # 兜底规则
}


def _match_action_chain(anchor_name: str) -> list:
    """根据锚点名查找匹配的动作链。"""
    matched = []
    for pattern, actions in ACTION_CHAINS.items():
        if re.search(pattern, anchor_name, re.I):
            matched.extend(actions)
    return list(set(matched))  # 去重


def pre_add_hook(anchor: Anchor, evidence_content: str, ws=None) -> dict:
    """evidence_add 前钩子。
    返回 {"allow": bool, "modifications": dict, "chain": list}
    ws 可选：如果提供，可基于完整 workspace 上下文决策。
    """
    chain = _match_action_chain(anchor.name)

    # 强 enforcement：strong quality 证据自动触发 cpe-check
    modifications = {}
    if "cpe-check" in chain and ws is not None:
        ev_count = sum(1 for e in ws.evidences if e.anchor_id == anchor.id)
        if ev_count > 0:
            modifications["cpe_required"] = True

    return {
        "allow": True,
        "modifications": modifications,
        "chain": chain,
    }


def post_update_hook(anchor: Anchor, evidence: Evidence, ws=None) -> dict:
    """evidence_add 后钩子。
    返回动作链执行结果（实际执行由 workspace_ops 层完成）。
    """
    chain = _match_action_chain(anchor.name)
    results = {}
    for action in chain:
        if action == "snapshot":
            results[action] = "queued"  # 异步不阻塞
        elif action == "cpe-check":
            results[action] = "pending_{}".format(anchor.name)
        elif action == "relation-list":
            results[action] = "check_{}_relations".format(anchor.id[:8])
        else:
            results[action] = "registered"
    return {"anchor_id": anchor.id, "chain": chain, "results": results}


def on_query_hook(anchor_name: str, query: str) -> dict:
    """recall 查询时钩子。
    根据查询类型建议工具链。
    """
    chain = _match_action_chain(anchor_name)

    # 查询中包含"矛盾/冲突"关键词 → 加做 cpe-scan
    if re.search(r"矛盾|冲突|攻击|contradiction|conflict", query, re.I):
        if "cpe-scan" not in chain:
            chain.append("cpe-scan")

    # 查询包含"所有/列表" → 加 anchor-list
    if re.search(r"所有|全部|list|列表|all", query, re.I):
        if "anchor-list" not in chain:
            chain.append("anchor-list")

    return {"query": query, "suggested_chain": chain}


def get_action_stats():
    """返回动作注册表统计。"""
    return {
        "total_patterns": len(ACTION_CHAINS),
        "patterns": {p: len(a) for p, a in ACTION_CHAINS.items()},
    }
