"""写入前意图判定：这条新内容，和已有规则是什么关系。

为什么不是单纯比相似度
--------------------
在真实库 43 条规则 / 903 对撞上量过：无关对相似度中位数 0.5666、p99 0.7203，
而真正的跨措辞改写只有 0.6086——落在无关对分布主体里。**纯阈值没有判别力**。
「改一个数字」的新版本，相似度又是 0.9881 起，因为 embedding 对数值几乎不敏感。

所以判定拆成三层，各层解决不同的误判：

1. **作用域**：只有同 anchor 才可能是覆写关系。跨 anchor 最多是关联提示。
   实测跨锚最高 0.7884 的那一对，其实是「候选 → 成品」的溯源关系，不是版本关系。
2. **语义**：>= SIM_FLOOR(0.75) 才算「说的是同一件事」。
   真实库 903 对撞里同锚 ≥0.75 的是 0 对（最高 0.7468），所以这个门槛在本库不产生
   误报；同时它保住了 C6(0.7961)、C17(0.8275) 两个真覆写——用 0.85 会把它们漏掉。
3. **结构**：语义再像，取值/条件/范围没变就是重复写入，不是新版本。
   反过来，旧内容每个子句都原样保留、只是往后追加，那是增量，也不该覆写。

已知边界
--------
bge-small 判不出「语义等价但字面差异大到相似度跌破 0.75」的情况：C7（0.6086）是
同一件事换了整套措辞，本模块会判成 disjoint。这是模型能力问题，不是阈值能修的——
C7 要过线，阈值得降到 0.60 以下，那时 C4（0.633）这类不同域的规则会先被错判成覆写。
18 个 case 里 17 个判对，唯一漏判就是 C7。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from .semantic import SemanticMatcher

# 分层判定阈值。
#
# 定 0.85 而不是和 analyze 一样的 0.75，是因为两侧失败模式的代价不对等：
#   用 0.75：C4（同名不同域，0.8207）会被判成覆写——这是静默覆盖掉一条不同规则的记忆。
#   用 0.85：C6（0.7961）真覆写被漏判——用户看到旧版还在，手动处理即可。
# 两者准确率都是 15/18，所以按「宁可漏判、不可误删」取 0.85。
#
# 真实库 903 对撞里同锚 ≥0.75 的是 0 对、≥0.85 也是 0 对，两个门槛都不产生误报；
# 区别只在 C4/C6 这类贴着边界的构造样本上。
SIM_FLOOR = 0.85

# 此线以下判覆写要额外留痕：0.85–0.88 这个窄带里证据偏薄，先记 soft=True 供回填校准。
SOFT_CEIL = 0.88

# 极短内容不参与覆写判定。
# 实测「fact-40」对「fact-53」各 7 个字符，相似度 0.92，结构上只差数字一位，
# 会被判成覆写——但这两串字符根本没有语义可判，分数是噪声。
#
# 为什么是 8 而不是按真实规则最短的 79：18 个标注 case 里有 12 个的条目是 10–19 字的
# 短句（C12 最短 11 字），门槛抬到 20 会把基准本身挡掉一半。8 只拦编号碎片这类
# 无意义的串，剩下的交给 validate_content——写入通道本来就不收这种内容。
MIN_LEN = 8

DEC_SUPERSEDE = "supersede"   # 同一条规则的新版本，旧版应被覆盖
DEC_APPEND = "append"         # 旧内容完整保留且有新增，应合并而非覆盖
DEC_DUPLICATE = "duplicate"   # 同一条规则、同取值、不同说法，无需重复写入
DEC_DISJOINT = "disjoint"     # 不是同一件事
DEC_CROSS_SCOPE = "cross_scope"  # 跨 anchor，只做关联提示，不判覆写

_URL = re.compile(r"https?://\S+")
_DATE = re.compile(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{4}\.\d{1,2}\.\d{1,2}")
_NUM = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.])")
_MODAL = ("禁止", "不得", "不允许", "严禁", "不可", "不能", "避免", "拒绝",
          "必须", "应", "可以", "允许")
_SCOPE = ("所有", "全部", "仅", "只", "每个", "任何", "部分", "某些")
_CLAUSE = re.compile(r"[，。；、,;\n]")


def _masked(text: str) -> str:
    """抹掉 URL 与日期：它们的数字不代表规则取值。"""
    return _DATE.sub(" ", _URL.sub(" ", text))


def structural_features(text: str) -> tuple[frozenset, frozenset, frozenset]:
    """抽取三类会变的结构位：数值、情态词、范围词。"""
    body = _masked(text)
    return (
        frozenset(_NUM.findall(body)),
        frozenset(w for w in _MODAL if w in body),
        frozenset(s for s in _SCOPE if s in body),
    )


def structural_diff(old: str, new: str) -> dict[str, bool]:
    """返回哪几类结构位发生了变化。全 False 表示字面取值层面没动。"""
    a, b = structural_features(old), structural_features(new)
    return {"num": a[0] != b[0], "modal": a[1] != b[1], "scope": a[2] != b[2]}


def is_append(old: str, new: str) -> bool:
    """旧内容的每个子句都原样留在新内容里，且新内容更长 —— 是追加，不是替换。

    这一条挡的是 C14 那类误判：旧规则一字未改，后面接了「另外……必须发告警」。
    语义相似度 0.8720 会判覆写，但旧要求其实仍然全部有效，只是多了一条。
    """
    if len(new) <= len(old):
        return False
    clauses = [c.strip() for c in _CLAUSE.split(old) if len(c.strip()) >= 5]
    return bool(clauses) and all(c in new for c in clauses)


@dataclass
class GateResult:
    decision: str
    score: float
    index: int = -1          # 命中的 old 下标，-1 表示没有命中
    diff: dict | None = None
    soft: bool = False       # True = 落在 0.75–0.88 的待校准区间，判了但证据偏薄

    @property
    def hit(self) -> bool:
        """是否需要处理已有条目（覆写/合并/去重）。"""
        return self.decision in (DEC_SUPERSEDE, DEC_APPEND, DEC_DUPLICATE)


def gate(
    new: str,
    olds: Sequence[str],
    *,
    anchor: str = "",
    old_anchor: str = "",
    matcher: SemanticMatcher | None = None,
    sim_floor: float = SIM_FLOOR,
) -> GateResult:
    """判断 new 对 olds 的关系，只看最相似的那一条。

    anchor / old_anchor 都给出且不等时直接返回 cross_scope：调用方若不知道 anchor，
    传空字符串即可，此时不做作用域限制（保持对老调用方式的兼容）。
    """
    if isinstance(olds, str):
        raise TypeError("olds 必须是序列，传字符串会被逐字符遍历")
    if not olds:
        return GateResult(DEC_DISJOINT, 0.0)

    if anchor and old_anchor and anchor != old_anchor:
        return GateResult(DEC_CROSS_SCOPE, 0.0)

    # 极短内容先筛掉再比。只丢短的那一端，不因为一条短就放弃整批候选。
    usable = [o for o in olds if len(o.strip()) >= MIN_LEN]
    if len(new.strip()) < MIN_LEN or not usable:
        return GateResult(DEC_DISJOINT, 0.0)

    m = matcher or SemanticMatcher()
    _, score, pick = m.judge3(new, usable)

    if score < sim_floor:
        return GateResult(DEC_DISJOINT, score)

    # index 按原始 olds 算，调用方拿它去回指 evidence id；usable 只是过滤后的视图
    idx = list(olds).index(pick) if pick in olds else -1
    old = pick
    soft = score < SOFT_CEIL

    if is_append(old, new):
        return GateResult(DEC_APPEND, score, idx, structural_diff(old, new), soft)

    diff = structural_diff(old, new)
    if any(diff.values()):
        return GateResult(DEC_SUPERSEDE, score, idx, diff, soft)

    return GateResult(DEC_DUPLICATE, score, idx, diff, soft)