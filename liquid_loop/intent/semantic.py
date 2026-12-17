"""字面预处理与判定常量。本文件不再包含任何模型或向量。

## 输入 / 输出槽位
- ``strip_evidence_header`` / ``strip_boilerplate`` / ``_prep``：正文预处理，剥出处块与模板。
- ``DEC_SUPERSEDE`` / ``DEC_APPEND`` / ``DEC_DISJOINT`` / ``DEC_INSUFFICIENT``：判定三态常量。
- ``semantic_available``：恒为不可用，供残留调用方走 skip 降级路径而不是崩。

## 现行判定条件
- 相似度判定由 ``matcher.py`` 字面骨架 Dice 承担；本文件不做相似度计算。
- 调用方拿到不可用信号时走降级路径，不加载任何外部权重。

## 历史与边界依据
- 2026-12-15：bge-small-zh-v1.5 下线；随后一度换本地 Qwen3.5-4B 做 same/different，两次都把判定力
  押在外部权重上，违背零 LLM、零向量铁律。原 bge 实现连同阈值标定记录一并删除：留着等于留一条
  随时能接回去的旁路，而旁路正是问题本身。历史结论见 docs/intent_orchestration_map.md 与 git 历史。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

# 灰区下界。默认不启用（None）：取值依据是实测分布，而非人为保守设定。
#
# 2026-12-11 在真实库 43 条规则 / 903 对上量过分布：
#   中位数 0.5666，p90 0.6504，p99 0.7203，最低 0.3896
# 也就是说 bge-small 给「两句无关规则」的基线相似度就在 0.57 左右，不是手写 case
# 里那种 0.3。最早按 18 case 定 0.45，结果 94.57% 的对撞全部落进灰区；
# 抬到 0.65 又更糟——真正的跨措辞改写 C7 只有 0.6086，会被判成「明确不同」。
#
# 结论：绝对分数区间在当前 24M 模型 + 当前语料上无法把「改写」和「无关」分开，
# 灰区没有判别力，默认开等于把 99% 的对撞标成判不准，比二值还差。
# 保留这个入口是给将来更强的模型用：需要时设 LIQUID_INTENT_LOW_BAND=0.65 之类，
# 但开之前必须重跑 experiments/intent_engine/live_test.py 看分布有没有真的分开。
LOW_BAND: float | None = (
    float(os.environ["LIQUID_INTENT_LOW_BAND"])
    if os.environ.get("LIQUID_INTENT_LOW_BAND") else None
)

# 三态判定的取值，别用裸字符串散在各处
DEC_SUPERSEDE = "supersede"
DEC_DISJOINT = "disjoint"
DEC_INSUFFICIENT = "insufficient"

def _check_olds(olds) -> None:
    """olds 必须是 list[str]。

    这个守卫是踩出来的：传一个字符串进来，`for o in olds` 会逐字符遍历，
    每句话被切成单字去比，分数掉到 0.1 量级，判定静默变成「不重复」——
    不报错、不抛异常，只是结果全错。写测试时第一版就这么踩了。
    """
    if isinstance(olds, str):
        raise TypeError("olds 必须是 list[str]：传字符串会被逐字符遍历，分数静默失真")

# 证据正文开头的出处块：`[蒸馏 junshi_xxx_01 · 源军师调研 …]` / `[MemEvo规则·…]`
# 上限取 600：前缀里带 URL 的会超 200 字，实测这一处漏剥就贡献了 8 对跨 anchor 误判。
_HEADER_RE = re.compile(r"^\s*\[[^\]]{0,600}\]\s*")
_HEADER_HINT = re.compile(r"·|蒸馏|MemEvo|Marvis|候选|candidate|源军师|q_\d{8}")


def strip_evidence_header(text: str) -> str:
    """剥掉正文开头的方括号出处块，只留规则本身。

    实战实测：真实库里同一批蒸馏产出的规则前缀几乎一样，24M 模型把前缀当主体，
    903 对里 260 对被判重（28.79%），误覆写面全部来自这里。
    只剥第一块，且块内必须含出处特征词。

    剥完不足 20 字返回空串：这类正文除出处外几乎没有内容（实测「。主线域：vera。」
    那种），拿它去比相似度只会命中前缀。空串由调用方按「信息不足 → 不覆写」处理。
    """
    s = text.lstrip()
    m = _HEADER_RE.match(s)
    if not m:
        return text
    if not _HEADER_HINT.search(m.group(0)):
        return text
    rest = s[m.end():].lstrip()
    return rest if len(rest) >= 20 else ""


# 结构模板：头部字段行（为什么/生效/来源…）与跨规则复用的固定句。
# 这些串在多条规则里完全相同，不带规则语义，留着就会把不同规则拉到同一分数上。
_FIELD_LINE = re.compile(r"^\s*>\s*(为什么|生效|更新|来源|定位|版本暗号|备注)\s*[：:].*$", re.M)
_RULE_LINE = re.compile(r"^\s*-{3,}\s*$", re.M)
_FIXED_SENT = [
    "契约见报告 B 段候选 JSON（in/out/edge 齐备）；本地无可 import 模块，无任务集 AB 实测。",
    "本地无可 import 模块，无任务集 AB 实测。",
]


def strip_boilerplate(text: str) -> str:
    """去掉不影响规则含义的结构模板。"""
    t = _FIELD_LINE.sub("", text)
    t = _RULE_LINE.sub("", t)
    for s in _FIXED_SENT:
        t = t.replace(s, "")
    return re.sub(r"\n{2,}", "\n", t).strip()


def semantic_available() -> tuple[bool, str]:
    """恒为不可用：向量判定器已按零依赖铁律下线。

    保留这个函数只为让仍拿它做 skip 判断的旧测试正确跳过，
    而不是在构造阶段抛异常、看起来像大面积回归。
    """
    return False, ("语义/向量判定器已下线（零 LLM、零向量依赖），"
                   "覆写判定由 matcher.StructuralMatcher 承担")


def _prep(text: str) -> str:
    """进模型前的统一清理：剥出处块 → 剥结构模板。"""
    return strip_boilerplate(strip_evidence_header(text))
