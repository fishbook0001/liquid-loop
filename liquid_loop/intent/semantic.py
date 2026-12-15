"""语义覆写判定：bge-small-zh-v1.5 + 阈值 + 保守默认。

设计约束（来自实测）：
  1. 24M 参数的 bge-small 是本机能承受的上限，4B 判别器的收益不抵开销。
  2. mean pooling 必须按 attention_mask 加权——未屏蔽 padding 会让分数随 batch
     组成漂移（实测同一句在两种 batch 下差 0.02，足以翻转判定）。
  3. 阈值取 0.75 而非理论最优 0.634。0.634 只比最强负例（C4=0.6332）高 0.0008，
     等于把判定钉在针尖上；0.75 牺牲两条极端改写（C7/C16），换来负例零误判。
  4. 判不准一律 append。覆写会覆盖旧记忆且不可逆，漏判只是多留一条。

实测（18 case，干净口径）：阈值 0.75 → TPR 0.917 / TNR 1.000 / 平衡 0.958。

关于真实语料样本量（重要，防止高估）：从液环 4317 篇文档里按「语义近、措辞远」
挖出 62 对，但清洗掉表格行、JSON 字段、代码注释、加粗后只剩 8 对，人工复核约
3 对才是真正的跨措辞改写——其余是同一句在不同容器里的副本。真实语料里这类样本
极稀缺，这正是 18 case 一直是所有路线共同瓶颈的原因，不要拿 62 这个数字当证据。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

DEFAULT_MODEL = "/Volumes/Fishbook/models/bge-small-zh-v1.5"
DEFAULT_THRESHOLD = 0.75
MAX_LEN = 96

# 灰区下界。默认 **不启用**（None）：这不是保守，是实测结论。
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

# judge3 的 low_band 缺省哨兵。
# 不能用 None 当缺省：None 现在同时是「用全局默认」和「显式关闭」的表示，
# 一旦环境变量开了灰区，调用方就再也关不掉。用独立哨兵把两者分开。
_UNSET = object()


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
    """探测 bge 判定能力是否真的可用：依赖装好 **且** 权重在位。

    2026-12-15 修正：原来只查 torch / transformers，不查权重目录。
    bge-small 下线后依赖还在，函数照样返回 True，调用方（含 5 个测试文件）
    于是继续构造 ``SemanticMatcher`` 然后 FileNotFoundError——表现为大面积
    失败，而不是本该出现的 skip。判据必须是「能不能真的判」，不是「包有没有装」。

    返回 ``(可用, 原因)``。不可用时 reason 直接给人看，要能一眼分清是缺包还是缺权重。
    """
    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401
    except (ModuleNotFoundError, ImportError) as e:
        return False, f"语义匹配器可选依赖缺失: {getattr(e, 'name', str(e))}"
    if not Path(DEFAULT_MODEL).exists():
        return False, (f"bge 权重不在位: {DEFAULT_MODEL}（已按用户要求下线，"
                       f"覆写判定改由 LLM_MATCHER_MODEL 承担）")
    return True, ""


def _prep(text: str) -> str:
    """进模型前的统一清理：剥出处块 → 剥结构模板。"""
    return strip_boilerplate(strip_evidence_header(text))


class SemanticMatcher:
    """惰性加载：不构造就不 import torch，不占老机器的常驻内存。"""

    def __init__(self, model_dir: str = DEFAULT_MODEL, threshold: float = DEFAULT_THRESHOLD):
        self.model_dir = model_dir
        self.threshold = threshold
        self._tok = None
        self._model = None
        self._dev = None
        self._cache: dict[str, object] = {}

    def _ensure(self):
        if self._model is not None:
            return
        import torch
        from transformers import AutoModel, AutoTokenizer

        p = Path(self.model_dir)
        if not p.is_dir():
            raise FileNotFoundError(f"embedding 模型不在位: {p}")
        self._dev = "mps" if torch.backends.mps.is_available() else "cpu"
        self._tok = AutoTokenizer.from_pretrained(str(p))
        self._model = AutoModel.from_pretrained(str(p)).to(self._dev).eval()

    def embed(self, text: str):
        self._ensure()
        if text in self._cache:
            return self._cache[text]

        import torch
        import torch.nn.functional as F

        with torch.no_grad():
            b = self._tok([text], padding=True, truncation=True,
                          max_length=MAX_LEN, return_tensors="pt").to(self._dev)
            h = self._model(**b).last_hidden_state.float()
            m = b["attention_mask"].unsqueeze(-1).float()
            v = F.normalize((h * m).sum(1) / m.sum(1), dim=-1)[0].cpu()
        if len(self._cache) < 4096:
            self._cache[text] = v
        return v

    def score(self, new: str, old: str) -> float:
        return float(self.embed(new) @ self.embed(old))

    def judge(self, new: str, olds: list[str], threshold: float | None = None):
        """返回 (是否覆写, 最高分, 命中的旧句)。判不准一律 False。

        两侧先过 normalize：24M 模型不认识 staging/预发布 这类技术等价写法，
        靠词表补知识层，C16 因此从 0.7130 升到 0.9361。
        """
        _check_olds(olds)
        if not olds:
            return False, 0.0, None
        from .normalize import normalize

        t = self.threshold if threshold is None else threshold
        n = normalize(_prep(new))
        if not n.strip():
            return False, 0.0, None
        best, pick = -1.0, None
        for o in olds:
            oo = _prep(o)
            if not oo.strip():
                continue
            s = self.score(n, normalize(oo))
            if s > best:
                best, pick = s, o
        if best < 0:  # 旧句全是没有正文的空壳
            return False, 0.0, None
        return (best >= t), best, (pick if best >= t else None)

    def judge3(self, new: str, olds: list[str], threshold: float | None = None,
               low_band=_UNSET):
        """三态判定：返回 (decision, best, pick)，decision ∈ supersede|disjoint|insufficient。

        与 judge 的唯一区别是**不把「判不准」折进 False**：
          - supersede    : best >= threshold，应当覆写
          - disjoint     : 没到阈值，且不落在灰区
          - insufficient : 两类**默认启用**的子情形
              ① 新句剥完出处/模板后不足 20 字（信息不足）
              ② 旧句全是空壳，没有任何可比正文
            外加一类需显式开启的子情形：
              ③ low_band <= best < threshold（灰区，默认 lb=None 即关闭）

        为什么③默认关闭：2026-12-11 实测真实库 903 对，无关对相似度中位数就有 0.5666；
        任何固定绝对下限都会把绝大多数对撞卷进灰区，而真正的跨措辞改写 C7 只有 0.6086，
        与无关对分布重叠。灰区在当前 24M 模型上没有判别力，默认开等于把 99% 的对撞
        标成判不准，比二值更差。要开先重跑 experiments/intent_engine/live_test.py 看分布。

        为什么仍值得多这一个返回态：judge 的 False 把①②③和真正的 disjoint 混成一个
        False，事后无法区分「判定为无关」和「没能力判定」。前者可以直接放过，后者必须
        留痕，否则阈值永远只能靠手写 case 调，拿不到真实分布。

        边界：olds 为空时返回 disjoint——库里没有候选，不存在覆写关系，这不是「判不准」。
        这是与普通低分唯一不同的处理，别把它也归进 insufficient，否则空库会刷满灰区。
        """
        _check_olds(olds)
        if not olds:
            return DEC_DISJOINT, 0.0, None
        from .normalize import normalize

        t = self.threshold if threshold is None else threshold
        lb = LOW_BAND if low_band is _UNSET else low_band
        if lb is not None and lb <= 0:
            # 0 会让 best>=0 恒真，把每一条都判成灰区。这种「静默全灰」比报错更难查。
            raise ValueError(f"low_band 必须为正数或 None，收到 {lb!r}")
        n = normalize(_prep(new))
        if not n.strip():
            return DEC_INSUFFICIENT, 0.0, None  # 子情形①：新句无正文

        best, pick = -1.0, None
        for o in olds:
            oo = _prep(o)
            if not oo.strip():
                continue
            s = self.score(n, normalize(oo))
            if s > best:
                best, pick = s, o
        if best < 0:
            return DEC_INSUFFICIENT, 0.0, None  # 子情形②：旧句全空壳

        if best >= t:
            return DEC_SUPERSEDE, best, pick
        if lb is not None and best >= lb:
            return DEC_INSUFFICIENT, best, None  # 子情形③：灰区（默认不启用）
        return DEC_DISJOINT, best, None


def _selftest():
    m = SemanticMatcher()
    cases = [
        ("C16 跨措辞改写", "发布前必须先在 staging 跑一遍完整用例，全部通过才允许打 tag",
         "上线流程：先在预发布环境跑全量测试，通过后才允许标记版本", True),
        ("C4 同名不同域", "工具调用超时是 120 秒，超时后重试一次",
         "磁盘配额每月核查一次，超限只告警不阻断", False),
        ("C1 纯数值变更", "召回置信度下限是 0.3，置信度低于 0.3 的证据不进入活跃召回",
         "召回置信度下限改为 0.25，置信度低于 0.25 的证据不进入活跃召回", True),
        ("C15 无关主题", "数据库连接超时是 5 秒，超时直接回滚事务", "邮件签名统一加职务行", False),
        ("C7 同义改写（已知边界）", "所有报告只用 Markdown 格式，结论写在最前面",
         "对外文书一律用 Markdown，开头先给结论", True),
    ]
    ok = 0
    for name, new, old, want in cases:
        got, s, _ = m.judge(new, [old])
        flag = "PASS" if got == want else "FAIL"
        ok += got == want
        print(f"  {flag} {name:22s} score={s:.4f} 期望={want} 实得={got}")
    print(f"自检 {ok}/{len(cases)}")


if __name__ == "__main__":
    _selftest()