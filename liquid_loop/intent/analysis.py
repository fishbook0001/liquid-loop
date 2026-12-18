"""分析层：在绑定关系上判定这句话对记忆意味着什么动作。

## 输入 / 输出槽位
- 输入：用户原文 ``text``、候选记忆 ``candidates``（可空）、可选 ``matcher``。
- 输出 ``IntentFrame``：``act``、``text``、``target``（绑定记忆 id，无绑定为空）、``score``、``reason``。
- 动作枚举（互斥）：QUERY 召回不写 / SUPERSEDE 旧版作废 / APPEND 追加约束、旧版仍有效 /
  WRITE 新事实新规则 / IGNORE 不入记忆。

## 现行判定条件
1. 疑问且带指代（或缺规范词）→ QUERY，不写。
2. 有候选：``judge3`` 判 SUPERSEDE → 命中；增量词且分数 < ``STRONG`` → APPEND，否则 SUPERSEDE；
   未命中且成形规则句 → WRITE，否则 IGNORE。
3. 无候选走字面绑定兜底：绑定分 ≥ ``BIND_MIN(0.45)``；有增量词 → APPEND；
   top1–top2 分差 ≥ ``MARGIN_MIN(0.08)`` → SUPERSEDE；分差不足 → WRITE（不覆写）。
4. 成形规则句无命中 → WRITE；祈使不成形 → 低置信 WRITE；其余 IGNORE。

## 历史与边界依据
- 判定只依赖绑定结果与感知信号，不引入额外模型；每次判定留 reason，便于事后区分感知漏词还是绑定分错。
- ``STRONG`` 与 ``SIM_FLOOR(0.60)`` 对齐：判为同一件事后，增量词只写进 reason 供影子观察，
  不再单独否决覆写；A/B 依据见源码阈值注释（临界点 C2 0.647，0.62–0.65 区间未测到更优阈值，只在「保留否决权 /
  取消否决权」间选后者）。
- 早期单靠原始字面重合在 C4/C15/C18 误判覆写（等于误删记忆）；剥壳与骨架化用于消解该交错。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .cognition import bind, margin
from .gate import SIM_FLOOR
from .perception import Signals, perceive
from .semantic import DEC_INSUFFICIENT, DEC_SUPERSEDE

# 绑定分低于此值视为没对上任何已有记忆
BIND_MIN = 0.45
# 第一与第二候选分差小于此值视为有歧义，不做覆写
MARGIN_MIN = 0.08
# 强证据门槛：分数 ≥ STRONG 即视为「同一件事已确认」，不再让增量词表一票否决。
# 词表只能看到「同时 / 另外」这类表面标记，像「同时返回证据和结晶」里的「同时」
# 是并列而非追加，光靠词表会把它误判成 append（C2 就是这么错的）。
#
# 2026-12-15：判据从 bge 余弦换成骨架 Dice 后，0.88 这个值失去坐标系了。
# 新尺度里「判为同一件事」的门槛就是 SIM_FLOOR(0.60)，不存在更高的第二档；
# 保留 0.88 会让本条件几乎恒真（实测同锚对里只有 0.411% 能越过 0.88），
# 等于让增量词无条件否决覆写——C2 因此一直被判成 append。
# 与 SIM_FLOOR 对齐后的含义：凡判定为同一件事，增量词只写进 reason 供影子观察，
# 不再单独否决覆写。依据是 A/B：STRONG ∈ {0.60, 0.62} 时 analyze 15/18，
# {0.65, 0.70, 0.75, 0.80, 0.88} 全部 14/18，临界点在 C2 的 0.647——
# 0.62–0.65 区间无更优阈值，只有「保留否决权 / 取消否决权」两种设计，此处选后者。
STRONG = SIM_FLOOR

_MATCHER = None


def _default_matcher():
    """惰性单例：只在真的要判覆写时才构造判定器。现在它无状态、无权重。"""
    global _MATCHER
    if _MATCHER is None:
        from .matcher import StructuralMatcher

        _MATCHER = StructuralMatcher()
    return _MATCHER


class Act(str, Enum):
    """意图动作枚举：query / supersede 等取值。"""
    QUERY = "query"
    SUPERSEDE = "supersede"
    APPEND = "append"
    WRITE = "write"
    IGNORE = "ignore"


@dataclass
class IntentFrame:
    """意图帧：动作、文本、目标、评分与原因。"""
    act: Act
    text: str
    target: str = ""          # 绑定的记忆 id，无绑定时为空
    score: float = 0.0
    reason: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "act": self.act.value,
            "target": self.target,
            "score": round(self.score, 3),
            "reason": self.reason,
        }


def analyze(text: str, candidates: list | None = None, matcher=None) -> IntentFrame:
    """对一句话给出意图帧。candidates 为空时退化为「写入 / 询问」二分。

    有候选记忆时走字面骨架判据（matcher.StructuralMatcher，SIM_FLOOR 0.60）：
    剥掉出处块与模板、把取值槽抹成 <V> 后算 bigram Dice。早期单靠原始字面重合
    在 C4/C15/C18 上会误判覆写，等于误删记忆；剥壳与骨架化正是为消解那处交错。
    零 LLM、零向量依赖，判不准一律不下覆写结论。
    """
    sig = perceive(text)
    if not sig.text:
        return IntentFrame(Act.IGNORE, text, reason=["empty"])

    # ① 指代 + 疑问：必须回到上下文，不能写
    if sig.is_question and (sig.deixis or not sig.norms):
        why = ["question"]
        if sig.deixis:
            why.append("deixis:" + ",".join(sorted(sig.deixis)))
        return IntentFrame(Act.QUERY, text, reason=why)

    # ② 有候选记忆：语义判定优先
    if candidates:
        try:
            mm = matcher if matcher is not None else _default_matcher()
            dec, score, tgt = mm.judge3(text, [c.content for c in candidates])
        except (FileNotFoundError, ImportError, TypeError, ValueError) as exc:
            dec, score, tgt = DEC_INSUFFICIENT, 0.0, None
            hit = False
            reason_note = [f"semantic_unavailable:{type(exc).__name__}"]
        else:
            hit = dec == DEC_SUPERSEDE
            # 灰区（有相似但不够覆写）必须与「确实不是同一条」分开留痕。
            # 两者在旧 judge 里都是 no_match，混在一起等于把「判不准」当结论用掉，
            # 事后无从分辨，阈值就只能靠手写 case 调。
            reason_note = ["semantic"] + (["insufficient"] if dec == DEC_INSUFFICIENT else [])
        if hit:
            cid = next(c.id for c in candidates if c.content == tgt)
            if sig.increments and score < STRONG:
                return IntentFrame(Act.APPEND, text, cid, score,
                                   reason_note + ["increment:" + ",".join(sorted(sig.increments))])
            return IntentFrame(Act.SUPERSEDE, text, cid, score,
                               reason_note + ["score=%.3f" % score])
        if sig.has_rule_shape:
            return IntentFrame(Act.WRITE, text, score=score, reason=reason_note + ["no_match"])
        return IntentFrame(Act.IGNORE, text, score=score, reason=reason_note + ["no_match_no_rule"])

    # ③ 无候选记忆：字面绑定兜底（仅用于提示，不做破坏性动作）
    bindings = bind(sig, candidates or [])
    top = bindings[0] if bindings else None
    m = margin(bindings) if bindings else 0.0

    if top and top.score >= BIND_MIN:
        if sig.increments:
            return IntentFrame(
                Act.APPEND, text, top.candidate_id, top.score,
                ["bound", "increment:" + ",".join(sorted(sig.increments))]
                + top.evidence,
            )
        if m >= MARGIN_MIN:
            return IntentFrame(
                Act.SUPERSEDE, text, top.candidate_id, top.score,
                ["bound", "margin=%.2f" % m] + top.evidence,
            )
        # 有绑定但分差不足 MARGIN_MIN：可能是另一件事；走 WRITE 另起一条，不触发覆写
        return IntentFrame(
            Act.WRITE, text, top.candidate_id, top.score,
            ["ambiguous", "margin=%.2f" % m] + top.evidence,
        )

    # ④ 成形规则句且没对上已有记忆：新规则
    if sig.has_rule_shape:
        return IntentFrame(
            Act.WRITE, text, reason=["rule_shape", "norms:" + ",".join(sorted(sig.norms))],
        )

    # ⑤ 祈使但不成形：仍入记忆，但标记低置信由写入侧决定
    if sig.is_imperative:
        return IntentFrame(Act.WRITE, text, reason=["imperative"])

    return IntentFrame(Act.IGNORE, text, reason=["no_rule_shape"])