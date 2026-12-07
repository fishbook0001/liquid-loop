"""channel_fusion.py — 双路召回的分路归因与反馈校准（蒸馏 CoHyDE #2605.29271）。

CoHyDE 的结论不是「提升 8%」，而是：两个失效方向互补的检索通道，按常数权重
直接相加会互相拖累——规范查询时扩展通道注入噪声，模糊查询时字面通道贡献近零。
修法不是调一个更好的常数，而是让融合参数由下游命中反馈来定。

液环对应件：`generative_recall.calculate_activation` 的两路打分
    ① 整词/连续短语子串匹配  → 对应 CoHyDE 的「编码器精度」
    ② 中文 bigram 覆盖率      → 对应 CoHyDE 的「重写器鲁棒性」
现状是 `score = ① + cjk_weight * ②`，`cjk_weight` 是常数 1.0。

本模块只落一条不变量：
    分路贡献必须可归因；融合权重必须能从命中反馈里学，且被上下界卡死。

刻意不做：不做编码器训练、不调 LLM 重写、不引入向量库——液环是零训练栈。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from collections import Counter

BOUNDS = (0.2, 2.0)
DEFAULT_STEP = 0.1
DEFAULT_MIN_SAMPLES = 3


def score_channels(memory_text: str, cue_weights: dict, cue_grams,
                   cjk_weight: float = 1.0, bigrams=None) -> tuple[float, float, float]:
    """返回 (term, gram, total)，三者的口径与旧实现逐位一致。

    memory_text 需已小写；bigrams 传 _cjk_bigrams 函数以避免循环导入。
    """
    term = 0.0
    for kw, weight in cue_weights.items():
        if kw in memory_text:
            count = memory_text.count(kw)
            term += weight * (1 + math.log(count + 1))

    gram = 0.0
    if cue_grams:
        fn = bigrams
        mgrams = Counter(fn(memory_text)) if fn else Counter()
        if mgrams:
            hit = sum(min(c, mgrams[g]) for g, c in cue_grams.items())
            gram = cjk_weight * hit / sum(cue_grams.values())

    return term, gram, term + gram


@dataclass
class CalibrationRecord:
    query_kind: str
    term: float
    gram: float
    hit: bool
    action: str


@dataclass
class ChannelCalibrator:
    """按下游命中反馈调融合权重；样本不足时一律返回基准值，不猜。

    规则（方向取自 CoHyDE 的互补失效）：

      * 模糊查询命中，且分是 gram 通道给的 → gram 权重上调
      * 模糊查询未命中，且 term 通道压过了 gram → 上调（字面通道在模糊查询上失效）
      * 规范查询未命中，且 gram 通道压过了 term → 下调（噪声压过精确命中）
      * 其余情况不动

    只有累计观测 >= min_samples 才生效；权重限制在 [0.2, 2.0]。
    """

    base_weight: float = 1.0
    min_weight: float = BOUNDS[0]
    max_weight: float = BOUNDS[1]
    step: float = DEFAULT_STEP
    min_samples: int = DEFAULT_MIN_SAMPLES
    _w: float = field(default=None, repr=False)
    _n: int = 0
    history: list = field(default_factory=list)

    def __post_init__(self):
        if self._w is None:
            self._w = float(self.base_weight)

    @property
    def weight(self) -> float:
        return self._w if self._n >= self.min_samples else float(self.base_weight)

    @property
    def samples(self) -> int:
        return self._n

    def observe(self, query_kind: str, term: float, gram: float,
                hit: bool) -> CalibrationRecord:
        kind = "vague" if str(query_kind).lower().startswith("vague") else "standard"
        action = "no_change"
        if hit and kind == "vague" and gram > 0 and gram > term:
            self._w = min(self.max_weight, self._w + self.step)
            action = "raise_gram"
        elif (not hit) and kind == "vague" and term > gram:
            self._w = min(self.max_weight, self._w + self.step)
            action = "raise_gram"
        elif (not hit) and kind == "standard" and gram > 0 and gram > term:
            self._w = max(self.min_weight, self._w - self.step)
            action = "lower_gram"
        self._n += 1
        rec = CalibrationRecord(kind, float(term), float(gram), bool(hit), action)
        self.history.append(rec)
        return rec

    def to_dict(self) -> dict:
        return {"weight": self.weight, "raw_weight": self._w, "samples": self._n,
                "bounds": [self.min_weight, self.max_weight],
                "step": self.step, "min_samples": self.min_samples,
                "actions": [r.action for r in self.history]}
