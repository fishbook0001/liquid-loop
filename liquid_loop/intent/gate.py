"""写入前意图判定：这条新内容，和已有规则是什么关系。

为什么不是单纯比相似度
--------------------
2026-12-15 之前用 bge 语义匹配器时，在真实库 43 条规则 / 903 对撞上量过：
无关对相似度中位数 0.5666、p99 0.7203，而真正的跨措辞改写只有 0.6086——落在
无关对分布主体里。**纯阈值没有判别力**。该匹配器已下线，这些数字留作
「为什么必须分层」的历史依据，不再是当前判据的分数。

现在的判据是字面骨架 Dice：把取值槽抹成 `<V>` 再算 bigram 交集。
抹槽让「0.3 → 0.25」在相似度上看不出差别，所以数值变化只能靠 structural_diff 抓。
这和当年「语义判据对数值不敏感、必须另设结构层」是同一个结论，只是原因更直白。

所以判定拆成三层，各层解决不同的误判：

1. **作用域**：只有同 anchor 才可能是覆写关系。跨 anchor 最多是关联提示。
   实测跨锚最高 0.7884 的那一对，其实是「候选 → 成品」的溯源关系，不是版本关系。
2. **相似度**：>= SIM_FLOOR(0.60) 才算「说的是同一件事」。
   当前库同锚 65401 对里 ≥0.60 的 8887 对（13.59%），抽查主体是同模板的运行日志副本
   （上下文锚点日报、妙手上行事件），属真实重复而非判据偏松。
   0.60 取自 18 case 扫描的峰值区间 0.54~0.63 中段，不是从余弦尺度的 0.85 挪下来的。
3. **结构**：字面再像，取值/条件/范围没变就是重复写入，不是新版本。
   反过来，旧内容每个子句都原样保留、只是往后追加，那是增量，也不该覆写。

已知边界（2026-12-15 随判定器切换重测）
--------
判定由 matcher.StructuralMatcher 承担：先剥离取值槽算骨架 Dice，
再看 structural_diff 决定覆写还是重复。零 LLM、零向量、零权重，
两句话为什么算像，可以把 bigram 交集直接打出来看。

18 case 实测：matcher 层 13/18（峰值区间 0.54~0.63，取 0.60），
链路口径以 daily_check 为准。确定性失败分两类：
  漏判 C6/C16/C7——整套换措辞，骨架字面几乎无交集。这是零向量的确定代价。
  误判 C14/C18——字面高度重合但不是同一条，由 is_append 与取值位兜住。

漏判的实际后果是旧版留着、新版另起一条，属于多一条冗余，不是静默覆盖。
真正危险的方向是反过来的：把不同规则判成同一条会静默删掉记忆，
CLI 侧的对撞检查专门盯这个方向。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from .matcher import StructuralMatcher

# 分层判定阈值。
#
# 2026-12-15：判据从 bge 余弦换成骨架 Dice 后重标定，0.85 → 0.60。
# 0.85 是余弦尺度上的线，直接套到字面尺度会把 C3(0.657)、C12(0.737)、
# C17(0.636) 这些明显同一条的判成 disjoint——尺度不同，分数线不能沿用。
#
# 0.60 来自 18 case 全区间扫描：准确率峰值落在 0.54~0.63，取中段。
# 两侧失败固定是 C6/C16/C7（整套换措辞，骨架无交集，漏判）与 C14/C18
# （字面重合但非同一条，靠 is_append 和取值位兜住）。
# 仍然是「宁可漏判、不可误删」：误覆写会静默丢记忆，漏判只是多留一条。
SIM_FLOOR = 0.60

# 此线以下判覆写要额外留痕：0.60–0.66 这个窄带里证据偏薄，先记 soft=True 供回填校准。
SOFT_CEIL = 0.66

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

# 枚举取值位（2026-12-15 增补）。
#
# 起因：C17「默认日志级别是 info」→「改为 warn 及以上」，判定器正确认出是同一条规则，
# 但 structural_features 只抽数值/情态/范围，info 与 warn 一个都抓不到，diff 全 False，
# 于是落到 duplicate——「同一条规则同取值、无需写入」。真覆盖时把旧版当重复静默丢掉，
# 是新值丢了而不是旧值丢了，但同样是一次无声的数据损失。
#
# 只收「确定性高、归一无歧义」的离散取值。warning 归到 warn、fatal 归到 error，
# 避免同义写法被当成变化；开关类中英文一起收。不扩到自由文本形容词，
# 那会把「说得更完整」误判成取值变化，反而制造误覆写。
_ENUM: dict[str, str] = {
    "debug": "debug", "trace": "debug",
    "info": "info",
    "warn": "warn", "warning": "warn",
    "error": "error", "fatal": "error",
    "开启": "on", "打开": "on", "启用": "on",
    "关闭": "off", "禁用": "off",
}


def _enum_values(text: str) -> frozenset:
    low = text.lower()
    out = set()
    for word, canon in _ENUM.items():
        # 英文词加词边界：information / informed 不该命中 info。中文无词边界问题。
        if word.isascii():
            if re.search(rf"(?<![a-z]){word}(?![a-z])", low):
                out.add(canon)
        elif word in low:
            out.add(canon)
    return frozenset(out)


def _masked(text: str) -> str:
    """抹掉 URL 与日期：它们的数字不代表规则取值。"""
    return _DATE.sub(" ", _URL.sub(" ", text))


def structural_features(text: str) -> tuple[frozenset, frozenset, frozenset, frozenset]:
    """抽取四类会变的结构位：数值、情态词、范围词、枚举取值。"""
    body = _masked(text)
    return (
        frozenset(_NUM.findall(body)),
        frozenset(w for w in _MODAL if w in body),
        frozenset(s for s in _SCOPE if s in body),
        _enum_values(body),
    )


def structural_diff(old: str, new: str) -> dict[str, bool]:
    """返回哪几类结构位发生了「取值替换」。全 False 表示没有可认定的取值变更。

    2026-12-15 修正语义：此前是「集合不相等即为变化」，于是「一侧为空、另一侧有新值」
    也被算作变更——那是**新增内容**，不是**替换取值**。

    真实库对撞里这类误判成片出现：清理日志类记录后仍有 393 对被判覆写，抽查 5 对
    全是误判，例如「[交叉候选] 记忆成核」对「[交叉候选] 稳态铁律」（旧侧无数字、
    新侧有 40/c≥1）、Marvis 协作边界_R20 对跨模态对齐_R26（旧侧无枚举、新侧有「启用」）。
    它们彼此不是版本关系，只是恰好共用模板。

    现在的口径：只有两侧**都出现**某一类结构位、且取值不同，才认定是取值替换。
    一侧为空一律不认——方向安全：漏判只多留一条旧规则，误判会静默覆盖一条不同的规则。
    """
    a, b = structural_features(old), structural_features(new)
    out = {}
    for name, x, y in (("num", a[0], b[0]), ("modal", a[1], b[1]),
                       ("scope", a[2], b[2]), ("enum", a[3], b[3])):
        # 两侧都有且不同 → 取值被替换；任一侧为空 → 新增/缺失，不算替换
        out[name] = bool(x) and bool(y) and x != y
    return out


_CLAUSE_SPACE = re.compile(r"[\s，。；、,;\n]+")


def _clause_key(text: str) -> str:
    """抹掉空白与句读标点后再做包含判断：标点/空格差异不该让同一子句漏配。"""
    return _CLAUSE_SPACE.sub("", text)


def is_append(old: str, new: str) -> bool:
    """旧内容的每个子句都原样留在新内容里，且新内容更长 —— 是追加，不是替换。

    这一条挡的是 C14 那类误判：旧规则一字未改，后面接了「另外……必须发告警」。
    语义相似度 0.8720 会判覆写，但旧要求其实仍然全部有效，只是多了一条。
    """
    if len(new) <= len(old):
        return False
    clauses = [c.strip() for c in _CLAUSE.split(old) if len(c.strip()) >= 5]
    new_key = _clause_key(new)
    return bool(clauses) and all(_clause_key(c) in new_key for c in clauses)


@dataclass
class GateResult:
    decision: str
    score: float
    index: int = -1          # 命中的 old 下标，-1 表示没有命中
    diff: dict | None = None
    soft: bool = False       # True = 落在 SIM_FLOOR(0.60)~SOFT_CEIL(0.66) 的待校准区间，判了但证据偏薄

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
    matcher: StructuralMatcher | None = None,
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

    m = matcher or StructuralMatcher()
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