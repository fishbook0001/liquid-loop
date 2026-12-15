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

已知边界（2026-12-15 随判定器切换重测）
--------
bge-small 已按用户要求下线，判定改由 LlmMatcher（本地 Qwen3.5-4B）承担，
离散判定：同一条给 0.95、不是给 0.10，不再有 0.75–0.85 的灰区。
18 个 case 上 analyze 17/18、gate 17/18，唯一漏判是 C2——
「默认不返回证据」→「默认返回证据」，主语对象完全一致、只差一个否定词，
4B 仍判成两件不同的事。提示词已显式写入「方向反转仍是同一条」并给了示例，
同源的范围收窄（C3）已判对；再往提示词里塞 C2 措辞就是拟合单个采样点，停手。

C17（info→warn）原先是 structural_features 缺「枚举取值位」导致的 duplicate 误判，
已由 _ENUM 补上；C6 / C7 整套换措辞的问题随判定器切换一并解决。

漏判的实际后果是旧版留着、新版另起一条，属于多一条冗余，不是静默覆盖。
真正危险的方向是反过来的：把不同规则判成同一条会静默删掉记忆，
CLI 侧的对撞检查专门盯这个方向。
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
    return frozenset(canon for word, canon in _ENUM.items() if word in low)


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
    """返回哪几类结构位发生了变化。全 False 表示字面取值层面没动。"""
    a, b = structural_features(old), structural_features(new)
    return {"num": a[0] != b[0], "modal": a[1] != b[1],
            "scope": a[2] != b[2], "enum": a[3] != b[3]}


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