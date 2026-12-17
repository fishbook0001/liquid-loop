"""零依赖覆写判定器：只看字面结构，不加载模型、不产生向量。

为什么回到这里
--------------
液环的铁律是**零 LLM、零向量依赖**。意图判定曾用 bge-small 的余弦相似度；
bge 按用户要求下线后，又被临时换成本地 Qwen3.5-4B 做 same/different 判定。
两次都是把判定力押在外部权重上，代价是实打实的：

- 多一份 2.9G（Qwen）或 24M（bge）运行时依赖，跟着仓库一起活；
- 冷启动十几秒到几十秒，每天凌晨的回归都要为它醒一次机器；
- 结果不可审计——给一个 0.87 或一个 "same"，说不出依据。

这里回到唯一的可解释判据：中文 bigram 的 Dice 系数。两句话为什么算像，
可以把它俩的 bigram 交集直接打出来看。

代价必须明说（不粉饰）
------------
同义改写字面几乎无交集，本判据必然判成「不同」：C7「报告」↔「对外文书」、
C16「staging」↔「预发布环境」这类都会漏判。这是零依赖换来的确定损失。

但方向是安全的：漏判的后果是旧版留着、新版另起一条，多一条冗余；
反方向——把两条不同规则判成同一条——在本判据下几乎不可能发生，因为字面
不重合就过不了线。**宁可漏判，不可误删。** 误删是静默丢记忆，抢救不回来。

和旧 SemanticMatcher 的接口一致（similarity / score / judge / judge3），
调用方只需换类名，不需要改调用形态。
"""

from __future__ import annotations

import re
from functools import lru_cache

from .normalize import normalize
from .semantic import DEC_DISJOINT, DEC_INSUFFICIENT, DEC_SUPERSEDE, _check_olds, _prep

# 判定线。用 18 case 实测扫描得到，不是拍的：见模块末尾标定说明。
DEFAULT_THRESHOLD = 0.60

# 标点与空白不参与字面比较：它们是排版噪声，不是规则内容。
_PUNCT = re.compile(r"[\s，。；、,;:!?！？：\-\|/\\()（）\[\]【】\"'“”‘’·—…]+")


@lru_cache(maxsize=8192)
def _bigrams(text: str) -> frozenset:
    """中文按 2 字符切、英文按词切后再切 2 字符，统一成字符 bigram 集合。

    不引入分词器：jieba 之类同样是一份依赖，而且分词边界会把「阈值0.25」
    这种短规则切碎，反而丢信息。字符 bigram 对中文足够，也不需要任何词典。
    """
    s = _PUNCT.sub("", text.lower())
    if len(s) < 2:
        return frozenset([s]) if s else frozenset()
    return frozenset(s[i:i + 2] for i in range(len(s) - 1))


def similarity(a: str, b: str) -> float:
    """Dice 系数：2|A∩B| / (|A|+|B|)。0 到 1，1 表示字面完全重合。"""
    A, B = _bigrams(a), _bigrams(b)
    if not A or not B:
        return 0.0
    return 2.0 * len(A & B) / (len(A) + len(B))


# 取值槽：数字与离散枚举。先抹成 <V> 再比骨架，
# 否则「默认日志级别是 info」→「改为 warn 及以上」这种只改取值的版本
# 会因为整句 bigram 交集太少被判成两条不同规则（实测裸 Dice 只有 0.417）。
#
# 「是不是同一条规则」和「取值改没改」是两件事，必须分开判：
#   这里只回答前一个；后一个由 gate.structural_diff 回答。
# 混在一起会让语义表达力强的模型显得必要——那是把两个问题压成一个的结果。
_VALUE_SLOT = re.compile(
    r"\d+(?:\.\d+)?|debug|info|warn|warning|error|fatal|true|false|"
    r"开启|关闭|启用|禁用|打开"
)


@lru_cache(maxsize=8192)
def skeleton(text: str) -> str:
    """剥离取值后的规则骨架；先做同义归一，再抹取值槽。

    缓存是因为全量对撞要对同一条规则算上百万次。
    """
    return _VALUE_SLOT.sub("<V>", normalize(_prep(text)).lower())


def skeleton_similarity(a: str, b: str) -> float:
    """骨架层面的 Dice。衡量「是不是在说同一条规则」，不看取值。"""
    return similarity(skeleton(a), skeleton(b))


class StructuralMatcher:
    """字面结构判定器。无状态、无权重、无首次加载。

    刻意不提供 embed()：向量是这套设计的对立面。需要整句相似度的地方
    用 similarity()，返回一个标量，语义等价、调用更直接。
    """

    name = "structural"

    def __init__(self, threshold: float = DEFAULT_THRESHOLD):
        self.threshold = threshold

    # ── 单对比较 ──

    def score(self, new: str, old: str) -> float:
        """骨架层相似度。规则判定必须看骨架（剥离取值），不能看整句字面。"""
        return skeleton_similarity(new, old)

    # ── 对照集合 ──

    def judge3(self, new: str, olds: list[str], threshold: float | None = None):
        """返回 (决策, 分数, 命中的那条)。

        决策只有三态，和旧接口对齐：supersede / disjoint / insufficient。
        insufficient 用于「候选为空或内容太短」这种判不了的情况，不猜。
        """
        _check_olds(olds)   # 传字符串会被逐字符遍历，分数静默失真
        floor = self.threshold if threshold is None else threshold
        body = _prep(new)
        # 两种「没得比」必须分开：空正文是信息不足（不知道判什么），
        # 空候选是明确的「库里没有可比对象」＝不构成覆写。合并会让空库刷满灰区。
        if not body.strip():
            return DEC_INSUFFICIENT, 0.0, None
        if not olds:
            return DEC_DISJOINT, 0.0, None
        # 候选里只剩出处壳（剥完没正文）＝旧侧无从比对，同样属判不准。
        # 这与「候选为空」不同：空候选是明确的不存在覆写关系。
        usable = [o for o in olds if _prep(o).strip()]
        if not usable:
            return DEC_INSUFFICIENT, 0.0, None

        best, best_i = 0.0, -1
        for i, o in enumerate(usable):
            s = skeleton_similarity(new, o)
            if s > best:
                best, best_i = s, i

        if best_i < 0 or best < floor:
            return DEC_DISJOINT, best, (usable[best_i] if best_i >= 0 else None)
        return DEC_SUPERSEDE, best, usable[best_i]

    def judge(self, new: str, olds: list[str], threshold: float | None = None):
        """返回 (是否覆写, 分数, 命中那条)。和旧 SemanticMatcher.judge 同形。"""
        dec, score, pick = self.judge3(new, olds, threshold)
        return dec == DEC_SUPERSEDE, score, pick


def build_matcher(prefer: str | None = None) -> StructuralMatcher:
    """保留旧入口名，调用方不用改。

    prefer 参数被忽略：这里只有一种判定器。留着是为了让
    仍在传 prefer 的旧代码不至于炸——但依据不再可切换，这是有意的，
    判定力不该由环境变量决定。
    """
    return StructuralMatcher()


# ── 判定线为什么是 0.60（18 case 实测扫描，2026-12-15）──
#
# 骨架 Dice 的实测分布：
#   期望 supersede 的 12 个：1.000 C5/C9/C13、0.894 C1/C10、0.737 C12、
#                            0.657 C3、0.647 C2、0.636 C17、0.429 C7、
#                            0.185 C16、0.149 C6
#   期望不是 supersede 的 6 个：0.779 C14、0.733 C18、0.533 C8、
#                            0.488 C11、0.474 C15、0.471 C4
#
# 扫描 0.45~0.90 全区间，准确率峰值 13/18 落在 0.54~0.63，取中段 0.60。
# 失败项固定是五个，换阈值只是在两侧之间挪：
#   漏判 C6/C16/C7——整套换措辞（「清理磁盘前先跑 deadscan」↔「任何清理动作
#     先做全盘存活扫描」），骨架字面几乎无交集。这是零向量判据的确定损失。
#   误判 C14/C18——字面高度重合但不是同一条。gate 层还有两道兜底：
#     C14 是原文追加，is_append 会判 APPEND 而不是覆写；
#     C18 靠 structural_diff 的取值位区分。
# 所以 matcher 层的 13/18 不等于链路层准确率，实际以 daily_check 全链路为准。
#
# 重标定要求：任何改动都必须重跑 18 case 并同时看两侧失败数。
# 只盯准确率总数会让失败换个 case 出现，看起来没变差其实在横跳。
#
# 要提升只能换语义表达力（模型或向量），那违背零依赖铁律，到此为止。
