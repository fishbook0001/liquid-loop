"""RAR — Relation-Augmented Retrieval for Liquid Loop (v2, indexed)：零向量结构化关系扩展检索。

## 输入 / 输出槽位
- 输入：候选记忆集合（按 ``agent_id`` 隔离）、查询文本。
- 输出：``idx.recall(query, top_k=5)`` → ``[(id, score, meta), ...]``；``build_or_cache`` 建
  token + 实体倒排索引与邻接表。

## 现行判定条件
- 索引：build 一次 O(N)；recall 仅按命中实体数展开，不做全量 O(N) jaccard 扫描。
- 缓存：``build_or_cache`` 按 ``state.updated_at`` 失效，避免每次重建。
- 枢纽实体：出现在超过 ``_HUB_CUTOFF(300)`` 条记忆的 token / 实体保留在倒排索引（种子定位用），
  不参与建边，避免度数平方膨胀。

## 历史与边界依据
- 纯结构化关系扩展 + 时序感知 + 偏好显式索引；不使用向量或模型权重。
"""
from __future__ import annotations

import math
import os
import re
import time
from functools import lru_cache
from datetime import datetime

# ── token / entity extraction ──────────────────────────────
_TOKEN = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]", re.I)
# 中文按单字切（与 selfspin 同源字符级：中文单字 + 英数串），虚词/高频字作
# 停用过滤，避免噪声。此前仅 [a-z0-9_]+ → 中文 _tokens 恒空 → 中文检索失效。
_CJK = re.compile(r"[\u4e00-\u9fff]")
_STOP_CJK = set(
    "的了吗呢吧啊哟哦嗯是与我不人都和也就很着没看说自己这那它她什么怎么哪"
)
_NAME = re.compile(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3})\b")
_ACR = re.compile(r"\b([A-Z]{2,6})\b")
_DATE = re.compile(
    r"\b(\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?|"
    r"\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?:,?\s*\d{4})?)\b"
)
_NUM = re.compile(r"\b(\d{3,}(?:\.\d+)?[kKmM]?)\b")
_QUOTE = re.compile(r'"([^"]{2,60})"')

_PREF_PAT = re.compile(
    r"\b(i|we|my|the user|user)\b\s+(?:really\s+|also\s+)?"
    r"(?:like|love|prefer|enjoy|hate|dislike|favorite|favourite|fond of|adore|am into|into)\b\s+"
    r"(?:to\s+|eating\s+|drinking\s+|watching\s+|reading\s+|playing\s+|listening to\s+|using\s+|wearing\s+|visiting\s+|going to\s+|the\s+)?"
    r"([A-Za-z][A-Za-z\s'\-]{1,40}?)(?:\.|\,|\band\b|\bbut\b|$)",
    re.I,
)
_PREF_INTENT = re.compile(
    r"\b(like|love|prefer|enjoy|favorite|favourite|hate|dislike|interested in|passionate about)\b", re.I
)
_RECENCY = re.compile(
    r"\b(latest|current|now|recent|recently|today|as of|updated|newest|most recent|these days)\b", re.I
)
_YEAR = re.compile(r"\b(19|20)\d{2}\b")
_MONTH = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?", re.I)

_STOP = set(
    """a an the and or but if then else when while for to of in on at by with from into about over under
    again further once here there all any both each few more most other some such no nor not only own same so than too very
    can will just should now i you he she it we they them his her its their my your our me him us as be been being have has had
    do does did having am are is was were this that these those what which who whom whose where why how one two three four five
    six seven eight nine ten also via per due off up down out after before between during without within get got getting make
    made makes making use used using would could might must shall""".split()  # noqa: SIM905
)

# tokens/entities appearing in more than this many memories are treated as hubs:
# kept in the inverted index (for seed location) but excluded from edge-building (avoid O(deg^2) blow-up)
_HUB_CUTOFF = 300


def _epoch(ts: str) -> float:
    ts = (ts or "").strip().replace("Z", "")
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(ts, fmt).timestamp()
        except ValueError:
            pass
    m = _YEAR.search(ts)
    if m:
        try:
            return datetime(int(m.group()), 1, 1).timestamp()
        except ValueError:
            pass
    return 0.0


def _struct_entities(text: str) -> set:
    """结构化强信号实体（专名 / 缩写 / 日期 / 大数 / 引号串）。"""
    es: set = set()
    for m in _NAME.findall(text or ""):
        w = m.strip()
        if len(w) >= 3 and w.lower() not in _STOP:
            es.add("N:" + w.lower())
    for m in _ACR.findall(text or ""):
        es.add("A:" + m.upper())
    for m in _DATE.findall(text or ""):
        es.add("D:" + m.replace("/", "-"))
    for m in _NUM.findall(text or ""):
        es.add("#:" + m)
    for m in _QUOTE.findall(text or ""):
        s = m.strip().lower()
        if s:
            es.add("Q:" + s)
    return es


def _tokens(text: str) -> set:
    out: set = set()
    for t in _TOKEN.findall(text or ""):
        tl = t.lower()
        if _CJK.match(t):                       # 中文单字：保留（过滤虚词）
            if tl not in _STOP_CJK:
                out.add(tl)
        elif len(tl) >= 3 and tl not in _STOP:  # 英文 / 数字：原逻辑
            out.add(tl)
    return out


def _jaccard(a: str, b: str) -> float:
    ta = set(_TOKEN.findall((a or "").lower()))
    tb = set(_TOKEN.findall((b or "").lower()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _jaccard_cached(qt: set, ct: set) -> float:
    """Jaccard using precomputed token sets (no re-tokenization)."""
    if not qt or not ct:
        return 0.0
    return len(qt & ct) / len(qt | ct)


def _extract_pref(content: str) -> set:
    objs: set = set()
    for m in _PREF_PAT.finditer(content or ""):
        obj = m.group(2).strip().lower()
        words = [w for w in re.sub(r"\s+", " ", obj).split()
                 if w not in _STOP and len(w) >= 2][:2]
        if words:
            objs.add("P:" + " ".join(words))
    return objs


def _category_of(state, anchor_id: str) -> str:
    a = next((x for x in state.anchors if x.id == anchor_id), None)
    return a.name if a else ""


def _pref_tokens(mid: str, idx: RARIndex) -> set:
    out: set = set()
    for p in idx.pref.get(mid, set()):
        out |= _tokens(p)
    return out


# ── 版本覆写（Rule Supersession）判据 2026-12-11 ─────────
# 同一对象（anchor + owner）内，新版本应压掉旧版本。骨架相同（数值/否定词归一后
# 的 jaccard ≥ 阈值）视为「同一规则的不同值」→ 只留最新；阈值可用
# LIQUID_SUPERSEDE_THRESH 调（默认 0.6，实测数值型覆写 0.69~1.00、同名不同域/增量补丁 0.25~0.47）。
# 仅影响返回列表，不删数据（审计视图仍可见）。
_NUM_RE = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_NEG_CHARS = set("不没无非勿")


def _version_sig(content: str) -> frozenset:
    txt = _NUM_RE.sub(" ", content or "")
    return frozenset(t for t in _TOKEN.findall(txt.lower()) if t not in _NEG_CHARS)


def supersede_thresh() -> float:
    """从环境变量读取胜出阈值，缺省回退常量。"""
    try:
        return float(os.environ.get("LIQUID_SUPERSEDE_THRESH", "0.6"))
    except ValueError:
        return 0.6


# ── 槽位自适应判定（2026-12-11）：同主体 + 同槽位 + 取值互斥 ───────
# 纯字面 jaccard 天然反转：同义改写（C6/C7）骨架低，而同名不同域（C4/C15）
# 反而高。这里改用可解释结构判定：
#   ① 同主体：首子句首 2 字符相同（中文主语起头），或首子句前 8 字字符集
#      containment ≥ 0.5，或共享 ≥4 位英文/数字强标识（Markdown、sha256），
#      兜底全文 containment ≥ 0.8。
#   ② 增量：新条含「但/另外/同时/永久/额外…」而旧条没有 → 追加约束，不覆写。
#   ③ 差异段：公共前缀对齐后，两边都 ≤6 字且互不共享，又不是值形态
#      （无数字/英文）→ 约束的是不同动作对象（全量备份 vs 索引重建），不覆写。
_SLOT_FUNC = set("的了是在要先把被后并和与或但另外此外以及同时才就都一个次做有仍还需且如若则其之也又很任何所有每条每")
_SLOT_ADD = ("但", "另外", "此外", "同时", "以及", "并且", "永久", "仍然", "额外",
             "还需", "尚需", "补充", "另外还", "不清理")
# 流程规范词：命中 ≥2 说明该句在约束「什么条件下可以做什么」，而非陈述一个取值。
_SLOT_TEMPLATE = ("必须", "才", "允许", "禁止", "不得", "一律", "只能", "需要",
                  "应", "完整", "全部", "通过")
_SLOT_STRONG = re.compile(r"[A-Za-z][A-Za-z0-9_.\-]{3,}")
_SLOT_CLAUSE = re.compile(r"[，。；：,.;:！？!?]")
# 2026-12-15：URL/域名不是「主体强标识」。12 条抖音调研正文共用来源域名
# v.douyin.com，被 _SLOT_STRONG 交集判成同一主体，导致 11 条被 1 条压掉
# （实测 jac 0.09~0.25，远低于 0.6 阈值，全部由 strong 分支触发）。
_SLOT_URLISH = re.compile(
    r"^(?:[a-z0-9-]+\.)+(?:com|cn|org|net|io|ai|co|me|dev|app|tv|ly|be|to|xyz|top|site|info|cc|so|link|page)(?:/.*)?$")


def _strong_idents(text: str) -> set:
    """技术专名强标识（Markdown / sha256 这类），剔除 URL 与域名成分。"""
    return {t for t in _SLOT_STRONG.findall((text or "").lower()) if not _SLOT_URLISH.match(t)}


@lru_cache(maxsize=8192)
def _slot_strip(text: str) -> str:
    """纯函数：去功能词/否定词/空白后的小写串。

    2026-12-15：加 lru_cache。回填后 2642 条证据使 suppression_map 的配对比较
    升到 O(N²)，同一文本被 _slot_strip 重复调用上万次（实测 29135 次调用 → 227 万次
    字符级 genexpr），召回耗时 913ms 里 650ms 耗在此处。缓存后语义不变、只去掉重复计算。
    """
    return "".join(c for c in (text or "").lower()
                   if c not in _SLOT_FUNC and c not in _NEG_CHARS and not c.isspace())


def _slot_head(text: str) -> str:
    cl = _SLOT_CLAUSE.split((text or "").strip())
    return _slot_strip(cl[0] if cl else "")[:8]


def _slot_lead2(text: str) -> str:
    """首子句的前两个有效字符：中文里这是主语的起头。"""
    cl = _SLOT_CLAUSE.split((text or "").strip())
    return _slot_strip(cl[0] if cl else "")[:2]


def _slot_diff(a: str, b: str) -> tuple:
    """以公共前缀对齐后剩下的部分（即两条真正不同的那一段）。"""
    k = 0
    for x, y in zip(a, b):
        if x != y:
            break
        k += 1
    return a[k:], b[k:]


def _slot_contain(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    sa, sb = set(a), set(b)
    return len(sa & sb) / max(1, min(len(sa), len(sb)))


def _slot_is_value(s: str) -> bool:
    return bool(re.search(r"[0-9]|[a-z]{3,}", s or ""))


def _rule_template_same(new: str, old: str) -> bool:
    """跨措辞改写的兜底：双方都是「条件→许可」型的流程规范句。

    C16：`发布前…全部通过才允许打 tag` vs `上线流程…通过后才允许标记版本`，
    字面重合极低（jac 0.28），但两侧各命中多个规范词，说明约束的是同一条流程。
    对照 C4/C15 是「超时/端口」这类取值句，规范词命中为 0，不会触发。
    """
    if len(new or "") < 12 or len(old or "") < 12:
        return False
    hn = sum(1 for w in _SLOT_TEMPLATE if w in new)
    ho = sum(1 for w in _SLOT_TEMPLATE if w in old)
    return hn >= 2 and ho >= 2


# ── 槽位之外的兜底判据（2026-12-11 引入，2026-12-15 换过实现）──────
# 槽位判定能把 C4/C15 挡住，但对「全词替换」无能为力：C16 两侧分别是
# staging/tag/用例 与 预发布/标记版本/测试，字面重合极低，槽位判不出来。
# 原实现是 bge-small 句向量 + 技术同义归一（18 case 17/18）；2026-12-15 因
# 「零 LLM、零向量依赖」铁律整体下线，现在这条路走的是 matcher.StructuralMatcher
# （骨架 bigram Dice，零依赖），语义模型分支已不存在。
#
# 仍默认关闭。历史实测结论偏负面，保留在此避免重复踩：
#   从 4317 篇文档挖出 62 对「语义近、措辞远」的样本，清洗掉表格行、JSON 字段、
#   代码注释后只剩 8 对，人工复核约 3 对才是真改写——这个数字撑不起任何统计。
#   即便在未清洗的 62 对上，槽位规则召回 77.4%、语义 100%，但把主语约束加回去
#   （不加就会误压 C4/C15 这类「同一槽位两个不同实体」），语义的正例覆盖会缩到
#   与槽位重叠，没有独立增益。判断依据仍是 18 case 与真实写入链路的沉淀。
# 需要时置 LIQUID_SEMANTIC_SUPERSEDE=1 开启，用于槽位规则明显不适用的新场景。
_SEM = None


def _semantic_enabled() -> bool:
    return os.environ.get("LIQUID_SEMANTIC_SUPERSEDE", "0") == "1"


def _sem():
    global _SEM
    if _SEM is None:
        from .intent.matcher import StructuralMatcher   # 零依赖，构造没有成本

        _SEM = StructuralMatcher()
    return _SEM


def semantic_same_rule(new: str, old: str) -> bool:
    """槽位之外的兜底判定。现在走骨架 bigram Dice（StructuralMatcher，零依赖零模型），
    构造无成本、不存在加载失败路径；关闭或输入为空时直接返回 False。

    两道前置，都是被实测打出来的：
      ① 主语必须一致。C4「工具调用超时」vs「网络请求超时」、C15「数据库连接」
         vs「HTTP 客户端」是同一槽位上两个不同实体的各自规定，当年 bge 语义分 0.78
         很高，但压掉其中一条就是丢数据。归一化后 C16 的「发布前」与「上线流程」
         都是「发布」，才允许判同版本。
      ② 含增量词而对方没有时不覆写（C8「但审计日志永久保留」、C14「另…」）。
    """
    if not _semantic_enabled() or not new or not old:
        return False
    try:
        from .intent.normalize import normalize

        n, o = normalize(new), normalize(old)
        if _slot_lead2(n) != _slot_lead2(o):
            return False
        if any(m in n for m in _SLOT_ADD) and not any(m in o for m in _SLOT_ADD):
            return False
        hit, _score, _ = _sem().judge(new, [old])
    except Exception:
        return False
    return hit


def slot_same_rule(new: str, old: str) -> bool:
    """new 与 old 是否「同一条规则的两个版本」（new 为写入序较后的一方）。"""
    if not new or not old:
        return False
    hn, ho = _slot_head(new), _slot_head(old)
    same = bool(_slot_lead2(new)) and _slot_lead2(new) == _slot_lead2(old)
    if not same:
        same = _slot_contain(hn, ho) >= 0.5
    if not same:
        sn, so = _strong_idents(new), _strong_idents(old)
        same = bool(sn & so)
    if not same:
        same = _slot_contain(_slot_strip(new), _slot_strip(old)) >= 0.8
    if not same:
        same = _rule_template_same(new, old)
    if not same:
        return False
    if any(m in new for m in _SLOT_ADD) and not any(m in old for m in _SLOT_ADD):
        return False
    # 差异段：两边都短、互不共享、又不是「值形态」→ 约束的是不同动作对象，
    # 例如「凌晨 2 点做全量备份」vs「凌晨 2 点做索引重建」。
    da, db = _slot_diff(_slot_strip(new), _slot_strip(old))
    if 0 < len(da) <= 6 and 0 < len(db) <= 6 and _slot_contain(da, db) < 0.3:
        if not (_slot_is_value(da) and _slot_is_value(db)):
            return False
    # 2026-12-15：差异段「长且互不共享」→ 约束的是不同内容对象，不是同一规则的两个版本。
    # 与上面那条短差异段判据对称：短差异=同一句的取值不同（挡掉），长差异=不同主题（也该挡掉）。
    # 触发场景：回填 2582 条存档后实测 2146 条（83%）被压，主体是共享模板前缀
    # （"[蒸馏" "[妙手上行]" "[doubao_distill" "[标签·"）而正文完全不同的条目——
    # 公共前缀对齐后差异段各自都长，此前无常量判据，于是被判成「同规则多版本」只留最新一条。
    # 2026-12-15 二修：原阈值 12 字过低。实测 12 条抖音调研（同一 distill 锚）差异段
    # 150~432 字、字符集 contain 0.47~0.74（中文常用字导致长文本 contain 恒高），仍被判
    # 同版本，11 条被 1 条压掉。C16 这类真改写差异段只有 24~29 字。
    # 改用「差异段绝对长度」做主判据：两边都 ≥80 字 = 两段独立论述，不是同一句的取值；
    # contain 只作辅助门（<0.8，只要不是几乎同文）。长度比字面指标稳，不受中文常用字饱和影响。
    if len(da) >= 60 and len(db) >= 60 and _slot_contain(da, db) < 0.85:
        return False
    # 2026-12-15 三修：详略两版不是「同规则的新旧值」。实测同一 distill 锚下的
    # 90~103 字摘要与 288 字全文被判同版本（差异段 contain 0.77~0.90，长度门卡的边），
    # 摘要条被压后该主题只剩一份长文。长度比 <0.5 = 内容量差一倍以上，按不同条目处理。
    if min(len(new), len(old)) / max(1, len(new), len(old)) < 0.5:
        return False
    return True

def suppress_superseded(items: list, thresh: float | None = None) -> set:
    """items: [{id, anchor, owner, content, timestamp}] → 应被压掉的旧版本 id 集。"""
    return set(suppression_map(items, thresh).keys())


def suppression_map(items: list, thresh: float | None = None) -> dict:
    """同 suppress_superseded，但返回 {被压 id: 压制它的保留 id}。

    保留 id 用于「谱系检索面继承」：旧条目被压后，它的措辞在 RAR 索引里
    仍应能命中新条目（2026-12-11，修 C7 中性查询在 RAR 路径空返回）。
    """
    t = supersede_thresh() if thresh is None else thresh
    groups: dict = {}
    for it in items:
        # 分组键含 type：结晶是证据的聚合体，不是它的「新版本」。缺 type 时退化为 ""，
        # 与旧分组等价（ll_recall._recs 等外部调用点不受影响）。
        groups.setdefault((it.get("anchor", ""), it.get("owner", ""), it.get("type", "")), []).append(it)
    out: dict = {}
    for grp in groups.values():
        # 时间倒序；同刻按 id 字典序归一（确定性，不受 set 迭代影响）
        # 2026-12-11 第二轮：胜负按「写入顺序」定（append-only 谱系），时间戳仅做同位裁决。
        # 理由：valid_from/时间戳是「事实何时为真」，不是「何时知道」；时间倒挂
        # (新变更被回填成更早时间)时按时间取新会压掉真正的新版本。写入序号由两个
        # 调用点(visible_candidates / ll_recall._recs)从 state 原序生成，缺省回退旧行为。
        grp.sort(key=lambda it: (int(it.get("_seq", 0)), str(it.get("timestamp", "")), str(it.get("id", ""))), reverse=True)
        kept: list = []
        for it in grp:
            sig = _version_sig(it.get("content", ""))
            dup = False
            for _kid, ksig, _ktext in kept:
                if not sig or not ksig:
                    continue
                # 字面骨架达标，或槽位自适应判定为同一条规则的旧版（2026-12-11）
                if (len(sig & ksig) / max(1, len(sig | ksig)) >= t
                        or slot_same_rule(_ktext, it.get("content", ""))
                        or semantic_same_rule(_ktext, it.get("content", ""))):
                    dup = True
                    break
            if dup:
                out[it["id"]] = _kid
            else:
                kept.append((it["id"], sig, it.get("content", "")))
    return out


class RARIndex:
    """RAR 倒排索引：词项倒排表与邻接表。"""
    def __init__(self):
        self.inv: dict = {}          # token/entity -> set(mid)
        self.adj: dict = {}          # mid -> {nbr: weight}
        self.content: dict = {}      # mid -> content
        self.ts: dict = {}           # mid -> epoch float
        self.struct: dict = {}       # mid -> set(STRUCT-only entities: N:/A:/D:/#/Q:)
        self.cat: dict = {}          # mid -> category
        self.owner: dict = {}        # mid -> owner agent_id (evidence)
        self.scope: dict = {}        # mid -> scope (memory)
        self.contrib: dict = {}      # mid -> contributors (memory)
        self.type: dict = {}         # mid -> type ("evidence"/"memory")
        self.source_tier: dict = {}  # mid -> provenance tier
        self.pref: dict = {}         # mid -> set(pref objects)
        self.pref_inv: dict = {}     # pref_object -> set(mid)
        self.ctoks: dict = {}         # mid -> content-only token set (cached for jaccard)
        self.version: str = ""
        self.size: int = 0

    # ── build ──────────────────────────────────────────────
    @classmethod
    def build(cls, cands: list, version: str = "", norm: float = 3.0) -> RARIndex:
        idx = cls()
        idx.version = version
        all_tokens: dict = {}
        for c in cands:
            mid = c["id"]
            content = c.get("content", "")
            _alias = " ".join(c.get("alias") or [])   # 被压旧版的原文（只进索引）
            idx.content[mid] = content
            idx.cat[mid] = c.get("category", "")
            idx.type[mid] = c.get("type", "")
            idx.source_tier[mid] = c.get("source_tier", "unknown")
            idx.ctoks[mid] = _tokens(content) | _tokens(_alias)   # 含被压旧版的措辞
            idx.ts[mid] = _epoch(c.get("timestamp", ""))
            idx.owner[mid] = c.get("owner", "")
            idx.scope[mid] = c.get("scope", "")
            idx.contrib[mid] = c.get("contributors", [])
            toks = _tokens(content) | _tokens(_alias) | _struct_entities(content)
            all_tokens[mid] = toks
            idx.struct[mid] = {t for t in toks if t[:2] in ("N:", "A:", "D:", "#:", "Q:")}
            for t in toks:
                idx.inv.setdefault(t, set()).add(mid)
            prefs = _extract_pref(content)
            if prefs:
                idx.pref[mid] = prefs
                for p in prefs:
                    idx.pref_inv.setdefault(p, set()).add(mid)
        # NOTE: adjacency is NOT prebuilt (would be O(deg^2) and dominates build
        # cost). Instead, 1-hop propagation is computed DYNAMICALLY inside
        # recall() — O(#seed entities × #neighbours) per query, i.e. O(hit).
        # This is what makes RAR recall faster than the baseline full O(N) scan
        # once the corpus is large/sparse.
        idx.ent = all_tokens   # memory_id -> set(token + struct entities)
        idx.size = len(cands)
        return idx

    # ── recall ─────────────────────────────────────────────
    def recall(self, query: str, top_k: int = 5, displace_thresh: float = 0.15,
               rar_top: int = 20, recency: bool | None = None,
               now: float | None = None, entity_bonus: float = 0.5,
               norm: float = 3.0, prop_budget: int = 40) -> list:
        q_tokens = _tokens(query) | _struct_entities(query)
        pref_intent = bool(_PREF_INTENT.search(query))

        # seeds: memories sharing any query token/entity (O(hit)); this covers
        # EVERY memory with jaccard>0 against the query (shared token ⟺ shared entity).
        seed_set: set = set()
        for t in q_tokens:
            seed_set |= self.inv.get(t, set())
        if pref_intent:
            for _mset in self.pref_inv.values():
                seed_set |= _mset   # pull all preference memories on intent

        # direct = max(char-Jaccard, entity-bonus for query-shared entities)
        # (the entity-bonus term is what lifts multi-session / temporal questions
        #  where the query and gold context share entities but few literal chars)
        direct = {}
        for mid in seed_set:
            j = _jaccard_cached(q_tokens, self.ctoks.get(mid, set()))
            shared = len(self.ent.get(mid, set()) & q_tokens)
            ent_sc = min(1.0, shared * entity_bonus) if shared else 0.0
            direct[mid] = max(j, ent_sc)

        # 1-hop propagation (DYNAMIC — O(hit) recall).
        # Optimisation: only propagate from the TOP-`prop_budget` seeds by direct
        # score. The bridging entity lives in the most query-relevant seeds, so
        # limiting the budget bounds propagation cost (else it is O(N·struct)),
        # while preserving the multi-session / temporal recall gains.
        now_ep = now if now is not None else time.time()
        recency_on = recency if recency is not None else bool(
            _RECENCY.search(query) or _YEAR.search(query) or _MONTH.search(query))
        prop: dict = {}
        prop_seeds = sorted(
            (m for m in seed_set if direct.get(m, 0.0) > 0),
            key=lambda m: (-direct.get(m, 0.0), -self.ts.get(m, 0.0), m))[:prop_budget]
        for mid in prop_seeds:
            base = direct[mid]
            for e in self.struct.get(mid, set()):
                inv = self.inv.get(e)
                if not inv or len(inv) > _HUB_CUTOFF:
                    continue   # skip hub tokens (avoid pulling the whole corpus)
                for nb in inv:
                    if nb == mid or nb in direct:
                        continue
                    w = min(1.0, 1.0 / norm)   # single shared-entity edge weight
                    sc = base * 0.15 + w * 0.5
                    if recency_on and self.ts.get(nb, 0) and self.ts.get(mid, 0):
                        age = abs(self.ts[nb] - now_ep)
                        rec = math.exp(-age / (180.0 * 86400.0))   # 180-day decay
                        sc *= (0.5 + 0.5 * rec)
                    if sc > prop.get(nb, 0.0):
                        prop[nb] = sc

        pref_score: dict = {}

        # 来源等级小幅度召回加权：只调整排序，不改准入；unknown/external 为 0。
        tier_weight = {"user": 0.10, "authority": 0.08, "verified": 0.05,
                       "agent": 0.0, "external": 0.0, "unknown": 0.0}
        source_score = {mid: tier_weight.get(self.source_tier.get(mid, "unknown"), 0.0)
                        for mid in set(direct) | set(prop) | set(pref_score)}
        if pref_intent:
            for mid in self.pref:
                ptoks = _pref_tokens(mid, self)
                if not ptoks or not q_tokens:
                    continue
                ov = len(q_tokens & ptoks) / max(1, len(q_tokens))
                pref_score[mid] = 0.1 + 0.4 * ov

        # confidence-gated rerank: protect baseline high-jaccard hits, fill the
        # remaining slots with RAR (seeds + propagated neighbours + pref boosts).
        def _score(m):
            return max(direct.get(m, 0.0), prop.get(m, 0.0), pref_score.get(m, 0.0)) \
                + source_score.get(m, 0.0)

        protected = [mid for mid in direct if direct[mid] >= displace_thresh]
        protected.sort(key=lambda m: (-_score(m), -self.ts.get(m, 0.0), m))
        prot_set = set(protected)

        pool = sorted(
            [m for m in direct if m not in prot_set] +
            [m for m in prop if m not in prot_set] +
            [m for m in pref_score if m not in prot_set],
            key=lambda m: (-_score(m), -self.ts.get(m, 0.0), m))  # 同分可复现
        ordered = (protected + pool)[:top_k]

        out = []
        for mid in ordered:
            sc = _score(mid)
            meta = {
                "rar_seed": mid in direct,
                "rar_propagated": mid in prop and mid not in direct,
                "pref": mid in self.pref,
                "type": self.type.get(mid, ""),
                "category": self.cat.get(mid, ""),
                "direct": round(direct.get(mid, 0.0), 3),
                "propagated": round(prop.get(mid, 0.0), 3),
                "pref_score": round(pref_score.get(mid, 0.0), 3),
                "source_tier": self.source_tier.get(mid, "unknown"),
                "source_score": round(source_score.get(mid, 0.0), 3),
            }
            out.append((mid, round(sc, 3), meta))
        return out

    # ── isolation-aware candidate enumeration (single source of truth) ──
    @staticmethod
    def visible_candidates(state, agent_id: str) -> list:
        """Same visibility/isolation rules as server ll_recall（2026-12-11 起逐条对齐，
        含匿名不返 evidence、失效/低置信拦截；本函数是这条规则的唯一实现处）。

        Returns list of dict {id, type, category, content, timestamp, owner, scope, contributors}.
        """
        cands: list = []
        _pos = {_e.id: _i for _i, _e in enumerate(state.evidences)}  # 证据在 state 中的写入序
        for e in state.evidences:
            # 2026-12-11 口径统一：与 ll_recall.py:225 同一条隔离规则——匿名（""）不返回
            # 任何 evidence，只留 consensus 结晶。"*" 是本地入口 WorkspaceState.recall()
            # 的显式全量身份（该入口无 agent 维度），二者必须区分，否则本地 recall 会空转。
            if agent_id != "*" and (not agent_id or e.agent_id != agent_id):
                continue
            if getattr(e, "superseded_by", False) or getattr(e, "archived", False):
                continue  # 08-18 对齐 ll_recall：被取代/归档证据退出召回候选
            if getattr(e, "invalidated_at", ""):
                continue  # 2026-12-11 对齐 ll_recall.py:229：生命周期失效证据退出活跃召回
            _conf = getattr(e, "confidence", 0.0)
            if 0.0 < _conf < 0.3:
                # 2026-12-11 对齐 ll_recall.py:235：d900-distorted 低置信失真拦截。
                # 但 confidence==0.0 是 add_evidence 的缺省「未评估」，不是「评估为不可信」；
                # 无条件 <0.3 会把未评估证据整批踢出活跃候选，导致 recall 空转、注意力增益失效。
                continue
            cands.append({
                "id": e.id, "type": "evidence",
                "_seq": len(cands),          # 写入顺序（覆写胜负裁决用，2026-12-11）
                "category": _category_of(state, e.anchor_id),
                "content": e.content, "timestamp": e.timestamp,
                "owner": e.agent_id, "scope": "", "contributors": [],
                "anchor": e.anchor_id,
                # visual_evidence_sidecar：原图引用随候选回传，recall 才能做粒度/时序门
                "source_ref": getattr(e, "source_ref", ""),
                "visual_ref": getattr(e, "visual_ref", ""),
                "visual_granularity": getattr(e, "visual_granularity", ""),
                "visual_region": getattr(e, "visual_region", []),
                "valid_from": getattr(e, "valid_from", ""),
                "invalidated_at": getattr(e, "invalidated_at", ""),
                "superseded_by": getattr(e, "superseded_by", ""),
                "source_tier": getattr(e, "source_tier", "unknown"),
            })
        for m in state.memories:
            if m.scope == "consensus" or (m.scope == "private" and agent_id in m.contributors):
                # 2026-12-11 ：结晶与证据同源过失效校验（旧版本成核后不能永不离场）
                if getattr(m, "superseded_by", "") or getattr(m, "invalidated_at", ""):
                    continue
                _m_anchor = ""
                for _eid in m.evidence_ids:
                    _ev = next((e for e in state.evidences if e.id == _eid), None)
                    if _ev is not None:
                        _m_anchor = _ev.anchor_id
                        break
                cands.append({
                    "id": m.id, "type": "memory",
                    # 结晶不改变它在谱系上的位置：继承来源证据的写入序，否则
                    # 「旧规则被成核」会因成核时间更晚而反压真正的新版本（C12）。
                    "_seq": min((_pos[_eid] for _eid in m.evidence_ids if _eid in _pos),
                                default=len(cands)),
                    "category": "(结晶)", "content": m.content,
                    "timestamp": m.formed_at,
                    # 2026-12-11：结晶归到其贡献者分组，否则与同证据不同 owner、漏压
                    "owner": (sorted(m.contributors)[0] if m.contributors else ""),
                    "scope": m.scope, "contributors": m.contributors,
                    "anchor": _m_anchor,
                    "source_tier": getattr(m, "source_tier", "unknown"),
                })
        # 版本覆写：同对象内旧值退出返回（判据与 ll_recall 共用本函数）
        smap = suppression_map(cands)
        if smap:
            # 谱系检索面继承（2026-12-11）：被压条目的原文挂在压制它的新条目上，
            # 供 RARIndex.build 只建索引、不改返回内容。否则以旧措辞查询时，
            # 新条目与查询无字面交集 → 低于 displace_thresh → 整个 case 空返回。
            _by_id = {c["id"]: c for c in cands}
            for _bad_id, _keep_id in smap.items():
                _k = _by_id.get(_keep_id)
                _b = _by_id.get(_bad_id)
                if _k is not None and _b is not None:
                    _k.setdefault("alias", []).append(_b.get("content", ""))
        return [c for c in cands if c.get("id") not in smap]


# ── process-local cache (keyed by agent_id + version) ───────
_CACHE: dict = {}


def build_or_cache(cands: list, version: str, agent_id: str, norm: float = 3.0) -> RARIndex:
    """按 agent/版本/范数键缓存并构建 RAR 索引。"""
    key = (agent_id, version, norm)
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    idx = RARIndex.build(cands, version=version, norm=norm)
    _CACHE[key] = idx
    return idx


def invalidate(agent_id: str | None = None, version: str | None = None):
    """Drop cached index(es). Call after /remember with the same agent_id."""
    if agent_id is None:
        _CACHE.clear()
    else:
        for k in list(_CACHE.keys()):
            if k[0] == agent_id and (version is None or k[1] == version):
                _CACHE.pop(k, None)
