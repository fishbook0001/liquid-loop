"""元认知层：机制注册表 + 触发统计 + 效果评估 + 自动调优建议。

## 输入 / 输出槽位
- 输出：已知机制清单（类型 / 状态 / 描述）、各机制触发次数与效果记录、激活 / 停用建议。

## 现行判定条件
- 注册表 ``MECHANISM_REGISTRY`` 登记能力；统计基于本机制当日触发记录与结果评估。

## 历史与边界依据
- 洞察三：液体环知道自身有哪些机制、触发几次、效果如何、哪些该激活或停用。
"""
from __future__ import print_function

import datetime
from collections import defaultdict


# ── 注册表: 液体环已知的能力 ──────────────────────────────────
MECHANISM_REGISTRY = {
    "cpe_guard": {"type": "safety", "status": "active", "description": "CPE 认知侵蚀拦截"},
    "workspace_ops": {"type": "nucleation", "status": "active", "description": "成核/衰减/稳定性刷新"},
    "self_refine": {"type": "evolution", "status": "active", "description": "后向自进化"},
    "hebbian_assoc": {"type": "memory", "status": "active", "description": "赫布共激活关联"},
    "recall_timed": {"type": "retrieval", "status": "active", "description": "多样性 protected replay"},
    "ontology_reasoner": {"type": "inference", "status": "disabled", "description": "DL 推理机(需手动启)"},
    "lifecycle_hourly": {"type": "evolution", "status": "active", "description": "活跃度分级"},
    "daily_briefing": {"type": "output", "status": "active", "description": "Duet 主动简报"},
    "perm_fence": {"type": "safety", "status": "active", "description": "权限围栏"},
    "ltf_reasoning": {"type": "inference", "status": "active", "description": "LTF 四机制"},
    "failure_diag": {"": "diagnostic", "status": "active", "description": "失败归因"},
    "run_gate": {"type": "concurrency", "status": "active", "description": "runGate 代际乐观锁 + stale run 终止（LC_454 落地）"},
    "goal_fsm": {"type": "autonomy", "status": "active", "description": "Goal 状态机（pending/active/paused/done/failed/cancelled）（LC_454 落地）"},
    "loop_pump": {"type": "execution", "status": "active", "description": "四级超时异步泵（queue/startup/compute + 指数退避）（LC_454 落地）"},
    "lc456_privacy_scope": {"type": "security", "status": "active", "description": "Evidence scope 字段 (session/shared/global) + source_agent_id 隐私边界 (LC_456 落地)"},
    "lc456_forgetting_curve": {"type": "lifecycle", "status": "active", "description": "Evidence importance 1-10 → half-life 映射 + recalled_at 续期遗忘曲线 (LC_456 落地)"},
    "lc456_hybrid_recall": {"type": "retrieval", "status": "active", "description": "BM25 + PageRank + RRF 三路混合检索管线 (LC_456 落地)"},
    "lc457_guard_chain": {"type": "safety", "status": "active", "description": "串行 guard chain (session/permission/rate/content/resource)，独立 failure mode，禁止短路返回 (Marvis REA 破甲 LC_457 落地)"},
    "lc457_startup_fsm": {"type": "orchestration", "status": "active", "description": "10 步启动协议 / spawn-ready 配对 + timeout (Marvis 启动协议逆向 LC_457)"},
    "lc457_token_cache": {"type": "auth", "status": "active", "description": "临时凭证 TTL cache + 0.8 TTL 刷新窗口 + expired 降级 (Marvis PCYYB pcyybTokenCache 逆向 LC_457)"},
    "lc457_a2a_agent_card": {"type": "interop", "status": "active", "description": "A2A Agent Card 注册表 (name + url + JSONRPC 1.0 + skills + streaming)，Marvis a2a_cards/ 格式"},
    "lc457_auto_prompt": {"type": "ux", "status": "active", "description": "自动推荐 prompt 注册表 (recmd_query 模式: trigger + category + template)，6 模板预置"},
    "lc457_memory_entries": {"type": "memory_model", "status": "active", "description": "长期记忆条目模型 (memory_id, source, type, title/summary/full, status, accessed_times)，Marvis memory.db 直读"},
    "lc457_agent_ops": {"type": "observability", "status": "active", "description": "Agent 运维仪表板 (agent_kind, event_type, result, duration_ms, day_key)，Marvis business.db 逆向"},
    "lc457_vector_index": {"type": "retrieval", "status": "active", "description": "512 维 sqlite-vec 向量索引 (MCP server/tool/skill 三类) + Tantivy 倒排索引"},
    "lc457_guard_rules": {"type": "safety", "status": "candidate", "description": "Guard 规则体 (Marvis 仅破出标识符名如 sessionGuard/_sessionGuard 等，规则体未破)"},
    "lc457_recall_payload": {"type": "protocol", "status": "candidate", "description": "Recall API payload 格式 (Marvis 仅破出端点 /marvis/pcyyb_recall_s，字段 schema 需 frida/HAR)"},
    # ── 洞察蒸馏 (2026-10-30, Marvis REA 破甲 LC_457 落地) ──
    "lc457_topic_derive": {"type": "memory_model", "status": "active", "description": "自动主题聚类 (Jaccard 关键词重叠 + type 分组 + summary/suggestions)，Marvis knowledgebase.db topic 逆向"},
    "lc457_access_sweep": {"type": "mechanism", "status": "active", "description": "访问热度 7d sweep (promote/demote/archive)，Marvis memory_entries accessed_times/status 逆向"},
    "lc457_agent_cards": {"type": "interop", "status": "active", "description": "Agent Card 热插拔注册表 (~/.liquid/agent_cards/ JSON)，Marvis a2a_cards/ 逆向"},
    "lc457_age_crypto": {"type": "security", "status": "active", "description": "age 文件加密 + Keychain passphrase 管理，Marvis 本机零加密耻辱反向落地"},
    # ── 第二波蒸馏 (2026-10-30, 军师调研 LC_458+462) ──
    "lc458_memory_gate": {"type": "safety", "status": "active", "description": "Exact Sources 写入契约 + CoverageGauge + fail-fast (Memory Tax LC_458 / 别让共同经历只剩摘要 LC_462)"},
    "lc458_benefit_tax": {"type": "mechanism", "status": "active", "description": "7d sweep 末尾追加 benefit_tax_report: access/staleness 效率净值 (LC_458 A3)"},
    "lc458_source_rag_bridge": {"type": "interop", "status": "active", "description": "AgentCard.retrieval_modes 声明 memory+raw_history 双通道合并 rerank (SourceRAGBridge LC_458 A1)"},
    # ── 第三波蒸馏 (2026-10-31, LC_463 全量候选执行) ──
    "lc463_probe_baseline": {"type": "safety", "status": "active", "description": "对抗样本基线:12 条 Persona Lock 探针 + 信号扫描引擎 + fail-fast 拦截 (LC_461 jailbreaks 蒸馏)"},
    "lc463_context_budget": {"type": "lifecycle", "status": "active", "description": "上下文预算控制器: evidence 按重要性堆叠,超预算进 overflow 不丢 (LC_459 DSH 上下文预算)"},
    "lc463_framework_config": {"type": "orchestration", "status": "active", "description": "框架-参数分离: ConfigPort 协议 + 单例参数入口 + schema 自文档 (LC_459 框架参数分离)"},
    "lc463_tool_self_report": {"type": "interop", "status": "active", "description": "Tool Self-Report 协议: ToolDef schema + ToolRegistry 热插拔 + LLM-ready 导出 (LC_460 mobile-mcp 蒸馏)"},
    "lc463_livememory_note": {"type": "knowledge", "status": "archived", "description": "LiveMemory 兼容性观测结论: LiquidLoop 已覆盖,不再跟进 (LC_459 评论)"},
    # ── 第四波蒸馏 (2026-10-31, retrieval benchmark + recall pipeline) ──
    "lc463_retrieval_benchmark": {"type": "retrieval", "status": "active", "description": "检索基准测试架: symbolic/keyword/hybrid 三策略对比 + recall@k/latency 曲线 + 向量占位 (write-first vs retrieval-first 冲突验证)"},
    "lc463_recall_pipeline": {"type": "orchestration", "status": "active", "description": "三阶段召回管线: Recall(Benchmark) → Budget(context_budget) → Safety(probe_baseline) 集成 (LC_459 DSH 上下文预算 + LC_461 探针)"},
    "lc463_guard_integration": {"type": "safety", "status": "active", "description": "Persona Lock 守卫接入写入管线: validate_for_write 双层扫描 (语法+语义),对齐 probe_baseline 信号引擎 (LC_461 蒸馏闭环)"},
    "lc467_reranker_stage": {"type": "retrieval", "status": "active", "description": "Stage 2.5 Cross-encoder 精排: term proximity + negation penalty + compound entity,对 budget pool 重排 (LC 467 文本召回类型落地)"},
    "lc469_certified_eval": {"type": "safety", "status": "active", "description": "写入凭证绑定 CertifiedEval (RSIHub 原则):防篡改签名 + 评估方法版本 + 阈值,独立于写入方法 (LC 469 RSIHub 落地)"},
}


class SelfModel:
    """液体环元认知: 知道自己在用什么。"""

    def __init__(self):
        self.activation_log = []
        self.mechanism_stats = defaultdict(lambda: {"triggers": 0, "successes": 0, "last_fired": None})
        self.session_start = datetime.datetime.now().astimezone().isoformat()

    def record_activation(self, mechanism, success=True, detail=""):
        self.mechanism_stats[mechanism]["triggers"] += 1
        if success:
            self.mechanism_stats[mechanism]["successes"] += 1
        self.mechanism_stats[mechanism]["last_fired"] = datetime.datetime.now().astimezone().isoformat()
        self.activation_log.append({
            "ts": self.mechanism_stats[mechanism]["last_fired"],
            "mechanism": mechanism,
            "success": success,
            "detail": detail[:80],
        })

    def get_status(self):
        total_triggers = sum(s["triggers"] for s in self.mechanism_stats.values())
        total_successes = sum(s["successes"] for s in self.mechanism_stats.values())
        return {
            "session_start": self.session_start,
            "total_triggers": total_triggers,
            "total_successes": total_successes,
            "overall_success_rate": round(total_successes / max(1, total_triggers), 3),
            "mechanisms": dict(self.mechanism_stats),
            "recent_activations": self.activation_log[-5:],
        }

    def find_cold_mechanisms(self, hours=24):
        """找到近期没被激活的机制 → 可能配置错误或被忽视。"""
        cold = []
        now = datetime.datetime.now().astimezone()
        for name, stats in self.mechanism_stats.items():
            if stats["triggers"] == 0:
                cold.append({"mechanism": name, "status": "never_fired_since_start"})
            elif stats["last_fired"]:
                try:
                    last = datetime.datetime.fromisoformat(stats["last_fired"])
                    if (now - last).total_seconds() > hours * 3600:
                        cold.append({"mechanism": name, "status": "silent_for_{}h".format(hours), "last": stats["last_fired"][:19]})
                except (KeyError, ValueError):
                    pass
        return cold

    def find_anomalous_mechanisms(self):
        """成功率异常低的机制 → 可能退化或失效。"""
        anomalous = []
        for name, stats in self.mechanism_stats.items():
            if stats["triggers"] >= 3 and stats["successes"] / stats["triggers"] < 0.5:
                anomalous.append({"mechanism": name, "success_rate": round(stats["successes"] / stats["triggers"], 2)})
        return anomalous


# 全局单例
_model = SelfModel()


def get_model():
    """返回全局自模型实例。"""
    return _model
