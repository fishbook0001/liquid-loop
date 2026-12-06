"""液环记忆分类+自动归纳（蒸馏自 Marvis knowledgebase.db, LC_457 破甲落地）

Marvis 破甲洞察:
  - Marvis 的 knowledgebase.db 自动生成 topic (topic_id, topic_name, topic_type,
    topic_category, summary, suggestions, last_llm_request_time)
  - 每条 memory 标 type (knowledge / gotcha / preference / workflow)
  - 按 accessed_times + last_accessed_at + status(active/terminated/pending) 三维生命周期

蒸馏到液环:
  ① 将 anchor.type (concept/person/project/event/evidence/mechanism/principle/general_rule)
     自动聚类: 同 type + 共享关键词 → 生成 topic anchor (type="mechanism")
  ② 访问热度驱动的 promote/demote lifecycle (7 天扫描)
  ③ 遗忘曲线 importance + 1 时提升稳定性

── 第二波蒸馏 (2026-10-30, 军师调研 LC_458+462) ──────────────────────────────
  ④ Exact Sources 写入契约 (LC_462 M1/D02): 每次 write_memory 必须携带
     source_ptr = {file, range, content_hash} 三元组; 无 source 则 fail-fast
  ⑤ Faithfulness CoverageGauge (LC_458 A2): 写入前计算 source vs summary 的
     关键词覆盖率, <阈值(默认 0.7) 触发告警或拒绝
  ⑥ Benefit-Tax Sweep (LC_458 A3): 7 天扫描末尾追加 benefit_tax_report,
     记录访问效率净值 (access_count / staleness_score)
  ⑦ Source-RAG 双通道检索 (LC_458 A1): AgentCard.retrieval_modes 字段声明
     本 agent 是否支持 memory+raw_history 合并 rerank

── 第三波蒸馏 (2026-10-31, 军师调研 LC 469 RSIHub) ──────────────────────────
  ⑧ Certified Evaluation (RSIHub 原则落地):写入产出绑定评估条件 + 评估器版本,
     评估链路独立于写入方法,结果防篡改,可审计回溯。
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field as _field
from datetime import datetime, timezone

_TOKEN = re.compile(r"[一-鿿]|[a-zA-Z0-9_]{2,}")


def _tokens(text: str) -> list[str]:
    raw = _TOKEN.findall(text or "")
    return [t.lower() for t in raw if len(t) >= 1 and not t.isspace()]


# ── 写入契约: Exact Sources 三元组 ──────────────────────────────────────────
@dataclass
class ExactSource:
    """摘要/复原锚定三元组 (LC_462 D02 — 破晓手记"别让共同经历只剩摘要")。

    每条 memory 写入时强制携带; 为空则 fail-fast 阻断写入。
    语义: summary 永远可以通过 (file, range, hash) 回到原文。
    """
    file: str                              # 来源文件路径或 URI
    lo: int = 0                            # 原文起始偏移 (行号/char)
    hi: int = 0                            # 原文结束偏移
    content_hash: str = ""                 # source 文本的 sha256 前 16 位

    def is_valid(self) -> bool:
        return bool(self.file) and self.hi >= self.lo

    def to_dict(self) -> dict:
        return {"file": self.file, "range": [self.lo, self.hi],
                "hash": self.content_hash}


@dataclass
class MemoryWriteRequest:
    """写入请求的强类型契约 (LC_462 M1 + LC_458 A4 双刃偏离约束)。"""
    summary: str
    source: ExactSource
    agent_id: str = ""  # 写入归属，write_memory 强制非空
    declared_loss: list[str] = _field(default_factory=list)  # 压缩丢掉了什么信息
    tags: list[str] = _field(default_factory=list)
    metadata: dict = _field(default_factory=dict)


class MemoryGateRejected(Exception):
    """写入被 MemoryGate 拒绝 (无 source / 压缩率过高 / 覆盖率过低)。"""


# ── Certified Evaluation (LC 469 RSIHub 原则落地) ─────────────────────────
@dataclass
class CertifiedEval:
    """写入凭证的认证评估字段 (RSIHub Certified Fields 模式,防篡改 + 可审计)。

    绑定写入条件到评估条件,确保:
      - 评估器独立于写入方法 (RSIHub Protected Runtime 等价语义)
      - 写入产出可追溯来源 + 评估阈值 + 时间戳
      - 任何字段变更都会导致签名失效
    """
    source_hash: str = ""            # ExactSource.content_hash
    coverage_score: float = 0.0      # faithfulness 覆盖率分数
    threshold: float = 0.7           # 所用阈值
    eval_method: str = "faithfulness_gate_v1"  # 评估器版本标识
    compression_ratio: float = 0.0   # 写入压缩率
    source_range: list[int] = _field(default_factory=list)
    declared_loss: list[str] = _field(default_factory=list)
    timestamp: str = ""              # ISO UTC 时间戳
    signature: str = ""              # 字段绑定签名

    def __post_init__(self) -> None:
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()
        if not self.signature:
            self.signature = self._compute_signature()

    def _compute_signature(self) -> str:
        """字段绑定签名:任意字段变更 → 签名失效。"""
        payload = (
            f"{self.source_hash}|{self.score_str()}|{self.threshold}|"
            f"{self.eval_method}|{self.source_range}|"
            f"{','.join(sorted(self.declared_loss))}|{self.timestamp}"
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def score_str(self) -> str:
        return f"{self.coverage_score:.3f}|{self.compression_ratio:.3f}"

    def is_tampered(self) -> bool:
        """签名校验:返回 True 表示字段被篡改。"""
        return self.signature != self._compute_signature()

    def to_dict(self) -> dict:
        return {
            "source_hash": self.source_hash,
            "coverage_score": self.coverage_score,
            "threshold": self.threshold,
            "eval_method": self.eval_method,
            "compression_ratio": self.compression_ratio,
            "source_range": self.source_range,
            "declared_loss": self.declared_loss,
            "timestamp": self.timestamp,
            "signature": self.signature,
        }


def certify_evaluation(
    source_hash: str,
    coverage_score: float,
    threshold: float,
    compression_ratio: float,
    source_range: list[int],
    declared_loss: list[str],
) -> CertifiedEval:
    """产出写入凭证的认证评估字段 (独立于写入方法,仅看评估结果)。"""
    return CertifiedEval(
        source_hash=source_hash,
        coverage_score=coverage_score,
        threshold=threshold,
        compression_ratio=compression_ratio,
        source_range=list(source_range),
        declared_loss=list(declared_loss),
    )


# ── CoverageGauge (LC_458 A2): 写入前 faithfulness 检验 ─────────────────────
def faithfulness_gate(source_text: str, summary_text: str,
                     threshold: float = 0.7) -> dict:
    """对比 source vs summary 的关键词覆盖率, 返回合规报告。

    契约:
      in: (source_text, summary_text)
      out: {score: float, passed: bool, missing: list, excess: list}
      edge: score < threshold → 上层应拒绝写入或告警
    """
    src_tokens = set(_tokens(source_text))
    sum_tokens = set(_tokens(summary_text))
    if not src_tokens:
        return {"score": 0.0, "passed": False, "missing": [], "excess": list(sum_tokens)}
    overlap = src_tokens & sum_tokens
    score = len(overlap) / len(src_tokens)
    return {
        "score": round(score, 3),
        "passed": score >= threshold,
        "missing": sorted(src_tokens - sum_tokens),
        "excess": sorted(sum_tokens - src_tokens),
    }


# ── write_memory 写入钩子 (整合 ExactSource + CoverageGauge) ────────────────
def write_memory(req: MemoryWriteRequest,
                coverage_threshold: float = 0.7) -> dict:
    """主题/记忆写入的标准入口 (LC_462 D02 落地)。

    强制契约:
      1. source 三元组必须有效 (fail-fast)
      2. 压缩率 >50% 时必须 declared_loss 非空
      3. 可选: source_text 存在时过 CoverageGauge
    返回写入凭证 {ok, source, coverage, ticket_id}。
    """
    from .identity import require_agent_id
    agent_id = require_agent_id(req.agent_id, where="write_memory")

    if not req.source.is_valid():
        raise MemoryGateRejected(
            "ExactSource 缺失: 写入必须携带 {file, range, hash}, "
            "否则无法在未来回溯原文 (LC_462 '别让共同经历只剩摘要')")

    compression_ratio = 0.0
    if req.metadata.get("source_text"):
        source_len = len(req.metadata["source_text"])
    else:
        source_len = max(req.source.hi - req.source.lo, 1)
    if source_len > 0:
        compression_ratio = 1.0 - min(len(req.summary) / source_len, 1.0)

    if compression_ratio > 0.5 and not req.declared_loss:
        raise MemoryGateRejected(
            f"压缩率 {compression_ratio:.0%} 超过 50% 但未声明丢失信息类别 "
            f"(declared_loss); 强制遵守双刃偏离契约 (LC_458 A4)")

    coverage = {"score": 1.0, "passed": True, "missing": [], "excess": []}
    if req.metadata.get("source_text"):
        coverage = faithfulness_gate(req.metadata["source_text"], req.summary,
                                     coverage_threshold)
        if not coverage["passed"]:
            raise MemoryGateRejected(
                f"CoverageGate 拒绝: faithfulness {coverage['score']} < {coverage_threshold}; "
                f"source 关键词缺失: {coverage['missing'][:5]} (LC_458 Faithfulness Gauge)")

    # Certified Evaluation (LC 469 RSIHub 原则):产出绑定评估条件的防篡改凭证
    certified = certify_evaluation(
        source_hash=req.source.content_hash,
        coverage_score=coverage["score"],
        threshold=coverage_threshold,
        compression_ratio=compression_ratio,
        source_range=[req.source.lo, req.source.hi],
        declared_loss=req.declared_loss,
    )

    return {
        "ok": True,
        "agent_id": agent_id,
        "source": req.source.to_dict(),
        "coverage": coverage,
        "certified": certified.to_dict(),
        "ticket_id": f"mw_{abs(hash(req.source.content_hash)) % 10**10:010d}",
    }


class TopicDerive:
    """锚点自动聚类 → theme-based topics。"""

    def __init__(self, jaccard_min: float = 0.3, min_cluster: int = 3):
        self.jaccard_min = jaccard_min
        self.min_cluster = min_cluster

    def cluster_anchors(self, anchors: list) -> list[dict]:
        by_type: dict[str, list] = defaultdict(list)
        for a in anchors:
            if not a.name or a.archived:
                continue
            t = getattr(a, "type", "concept") or "concept"
            by_type[t].append(a)

        topics: list[dict] = []
        for atype, group in by_type.items():
            if len(group) < self.min_cluster:
                continue
            clusters = self._linkage_cluster(group)
            for cl in clusters:
                if len(cl) < self.min_cluster:
                    continue
                topic_name = self._name_from_cluster(cl)
                suggestions = self._gen_suggestions(cl)
                topics.append({
                    "name": topic_name,
                    "type": atype,
                    "anchors": [a.name for a in cl],
                    "anchor_ids": [a.id for a in cl],
                    "summary": self._gen_summary(cl),
                    "suggestions": suggestions,
                })
        return topics

    def _linkage_cluster(self, items: list) -> list[list]:
        token_sets = {id(a): set(_tokens(a.name + " " + a.description)) for a in items}
        parent = {id(a): id(a) for a in items}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[ra] = rb

        n = len(items)
        for i in range(n):
            for j in range(i + 1, n):
                sa, sb = token_sets[id(items[i])], token_sets[id(items[j])]
                if not sa or not sb:
                    continue
                inter = len(sa & sb)
                union_sz = len(sa | sb)
                if union_sz > 0 and inter / union_sz >= self.jaccard_min:
                    union(id(items[i]), id(items[j]))

        groups: dict[str, list] = defaultdict(list)
        for a in items:
            groups[find(id(a))].append(a)
        return list(groups.values())

    def _name_from_cluster(self, cluster: list) -> str:
        c = Counter()
        for a in cluster:
            c.update(_tokens(a.name + " " + a.description))
        top = [tok for tok, _ in c.most_common(3)]
        return "_".join(top) if top else "unclustered"

    def _gen_summary(self, cluster: list) -> str:
        names = [a.name for a in cluster if a.name][:5]
        return f"自动聚类主题 (共 {len(cluster)} 条锚点): " + " / ".join(names)

    def _gen_suggestions(self, cluster: list) -> list[str]:
        names = [a.name for a in cluster if a.name][:3]
        return [
            f"查看 {' / '.join(names)} 之间的关联",
            f"对比 {names[0] if names else '核心条目'} 与同类锚点的差异",
            f"梳理 {names[0] if names else '该主题'} 的待办与下一步",
        ]


def sweep_access_frequency(anchors: list, ref_dt=None,
                           decay_days: int = 30,
                           demote_threshold: int = 2,
                           promote_threshold: int = 10) -> dict:
    """7 天扫描: 根据访问频率驱动 promote/demote lifecycle。"""
    from datetime import datetime, timezone
    ref = ref_dt or datetime.now(timezone.utc)
    promoted = demoted = archived = 0

    for a in anchors:
        a.recalc_staleness(ref)
        try:
            age = a.age_days(ref)
        except Exception:
            age = 0
        ev_count = len(a.evidence_ids)
        access = a.access_count

        if (a.staleness_score >= 0.85 and age >= 30 and ev_count == 0
                and access == 0 and not a.archived):
            a.archived = True
            a.archived_at = ref.isoformat()
            a.life_stage = "decaying"
            archived += 1
            continue

        if access >= promote_threshold and a.staleness_score < 0.5:
            a.life_stage = "evolving"
            a.stability = min(1.0, a.stability + 0.1)
            promoted += 1
            continue

        if access < demote_threshold and a.staleness_score > 0.7:
            a.life_stage = "decaying"
            a.stability = max(0.1, a.stability - 0.1)
            demoted += 1

        # ── Benefit-Tax 净值 (LC_458 A3): access / staleness ──────────────
        benefit_tax = {}
        for a in anchors:
            if a.archived:
                continue
            efficiency = (a.access_count / max(a.staleness_score, 0.01)
                          if a.staleness_score > 0 else float(a.access_count))
            benefit_tax[a.id] = {
                "name": a.name,
                "access": a.access_count,
                "staleness": round(a.staleness_score, 3),
                "efficiency": round(efficiency, 2),
                "verdict": "promote" if efficiency > 10 else ("demote" if efficiency < 1 else "hold"),
            }

        return {
            "promoted": promoted,
            "demoted": demoted,
            "archived": archived,
            "total": len(anchors),
            "benefit_tax": benefit_tax,
        }
