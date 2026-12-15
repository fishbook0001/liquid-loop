"""分析层：在绑定关系上判定这句话对记忆意味着什么动作。

四类动作，互斥：
  QUERY     要召回，不写
  SUPERSEDE 同一条规则的旧版本作废
  APPEND    在已有规则上追加约束（旧版本仍然有效）
  WRITE     新事实 / 新规则
  IGNORE    不入记忆

判定只依赖绑定结果与感知信号，不引入额外模型。每次判定都留 reason，
便于事后对照 case 定位是感知漏了词、还是绑定分错了。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .cognition import bind, margin
from .perception import Signals, perceive
from .semantic import DEC_INSUFFICIENT, DEC_SUPERSEDE

# 绑定分低于此值视为没对上任何已有记忆
BIND_MIN = 0.45
# 第一与第二候选分差小于此值视为有歧义，不做覆写
MARGIN_MIN = 0.08
# 语义分高于此值视为强证据，不再让增量词表一票否决。
# 词表只能看到「同时 / 另外」这类表面标记，像「同时返回证据和结晶」里的「同时」
# 是并列而非追加规则，光靠词表会把它误判成 append（C2 就是这么错的）。
STRONG = 0.88

_MATCHER = None


def _default_matcher():
    """惰性单例：只在真的要判覆写时才构造判定器。现在它无状态、无权重。"""
    global _MATCHER
    if _MATCHER is None:
        from .matcher import StructuralMatcher

        _MATCHER = StructuralMatcher()
    return _MATCHER


class Act(str, Enum):
    QUERY = "query"
    SUPERSEDE = "supersede"
    APPEND = "append"
    WRITE = "write"
    IGNORE = "ignore"


@dataclass
class IntentFrame:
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
        except (FileNotFoundError, ImportError) as exc:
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
        # 有绑定但分差太小：说明可能是另一件事，宁可新写也不误删
        return IntentFrame(
            Act.WRITE, text, top.candidate_id, top.score,
            ["ambiguous", "margin=%.2f" % m] + top.evidence,
        )

    # ② 成形规则句且没对上已有记忆：新规则
    if sig.has_rule_shape:
        return IntentFrame(
            Act.WRITE, text, reason=["rule_shape", "norms:" + ",".join(sorted(sig.norms))],
        )

    # ③ 祈使但不成形：仍入记忆，但标记低置信由写入侧决定
    if sig.is_imperative:
        return IntentFrame(Act.WRITE, text, reason=["imperative"])

    return IntentFrame(Act.IGNORE, text, reason=["no_rule_shape"])