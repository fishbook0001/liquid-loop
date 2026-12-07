"""两段式召回 — 先回定位、再按需取正文（PMM 可迁移点的最小落点）。

背景与边界:
  PMM（arXiv 2611.41408）的判据是「单轮检索的天花板不在排序，在证据召回本身」:
  单轮 R@10 只有 38.4%，把 top-k 塞进提示词时，预算被正文吃掉，能"看见"的候选很少。
  它的解法不是把排序调准，而是把记忆暴露成可下钻的对象（读取期再决定取舍）。

本模块只落一条不变量，不改检索算法、不改排序、不加模型:
  **同一份 token 预算下，先回定位（id + 一句 gist + 分数），再按需 fetch 正文。**

  这样做不承诺"召回更高"——排序还是原来那套。它承诺的是:
    1) 预算内可见的候选数显著变大（gist ≈ 80 字 vs 正文 ≤ 1000 字）
    2) 信息不丢：每个 locator 都能用 id 取回完整正文（fetch）
    3) 不引入代码执行、不引入沙箱需求（与 PMM 的 REPL 方案的关键区别）

用法:
    from liquid_loop.two_stage_recall import TwoStageRecall
    ts = TwoStageRecall(anchors, strategy="hybrid", locate_k=50, budget=500)
    locators, overflow = ts.locate("共识协议 版本")
    full = ts.fetch([l["id"] for l in locators[:3]])
"""

from __future__ import annotations

from dataclasses import dataclass, field

LOCATOR_GIST_CHARS = 80          # 定位文本上限：id 之外只说"这条讲什么"
FULL_TEXT_CHARS = 1000           # 与 RecallPipeline 现状一致，便于对照


@dataclass
class Locator:
    """一条定位记录：够判断"要不要取正文"，不含正文。"""
    id: str
    gist: str
    score: float = 0.0
    source: str = "memory"

    def as_dict(self) -> dict:
        return {"id": self.id, "gist": self.gist, "score": self.score,
                "source": self.source}


@dataclass
class LocateResult:
    query: str
    locators: list[Locator] = field(default_factory=list)
    overflow: list[Locator] = field(default_factory=list)
    used_tokens: int = 0
    budget: int = 0
    candidates_seen: int = 0     # Stage 1 实际返回（score>0）的条数

    @property
    def visible(self) -> int:
        return len(self.locators)


def _gist(rec: dict) -> str:
    """从候选里裁一句定位语。优先 description，其次 name。"""
    text = (rec.get("description") or rec.get("content") or "").strip()
    if not text:
        text = (rec.get("name") or "").strip()
    text = " ".join(text.split())
    return text[:LOCATOR_GIST_CHARS]


def _full_text(rec: dict) -> str:
    name = (rec.get("name") or "").strip()
    body = (rec.get("description") or rec.get("content") or "").strip()
    text = (name + " " + body).strip()
    return text[:FULL_TEXT_CHARS]


class TwoStageRecall:
    """定位/取回分离。定位阶段只花 gist 的预算，取回阶段按 id 精确拿全文。"""

    def __init__(self, anchors: list[dict], strategy: str = "hybrid",
                 locate_k: int = 50, budget: int = 500):
        from liquid_loop.retrieval_benchmark import _retrieve
        self._retrieve = _retrieve
        self.anchors = anchors
        self.strategy = strategy
        self.locate_k = locate_k
        self.budget = budget
        self._by_id = {a.get("id", ""): a for a in anchors if a.get("id")}

    # ── Stage A: 定位 ────────────────────────────────────────────
    def locate(self, query: str) -> LocateResult:
        from liquid_loop.context_budget import ContextBudget, ContextItem
        candidates, _ = self._retrieve(self.anchors, query, self.strategy,
                                       top_k=self.locate_k)
        locators = [Locator(id=c.get("id", "?"), gist=_gist(c),
                            score=float(c.get("score", 0.0)))
                    for c in candidates]

        items = [ContextItem(id=l.id, text=l.gist, source="locator",
                             importance=l.score) for l in locators]
        br = ContextBudget(budget=self.budget).build(items)
        kept_ids = {it.id for it in br.included}
        kept = [l for l in locators if l.id in kept_ids]
        over = [l for l in locators if l.id not in kept_ids]
        return LocateResult(query=query, locators=kept, overflow=over,
                            used_tokens=br.used, budget=self.budget,
                            candidates_seen=len(candidates))

    # ── Stage B: 取回 ────────────────────────────────────────────
    def fetch(self, ids: list[str]) -> dict[str, str]:
        out = {}
        for i in ids:
            rec = self._by_id.get(i)
            if rec is not None:
                out[i] = _full_text(rec)
        return out


def locators_to_prompt(locators: list[Locator]) -> str:
    """把定位结果排成一段可交给调用方的文本（不含正文）。"""
    return "\n".join(f"[{l.id}] ({l.score:.2f}) {l.gist}" for l in locators)
