"""感知层：从一句话里抽出可观测信号，不下结论。

## 输入 / 输出槽位
- 输入：一句用户原文；空串返回空信号，不抛异常。
- 输出 ``Signals``：``text``、``norms`` 规范词、``content`` 内容字、``increments``
  增量词、``deixis`` 指代词、``strong`` 强标识（英文 / 数字 / 路径）、``numbers``、
  ``is_question``、``is_imperative``；``has_rule_shape`` 由规范词与强标识计数推出。
- 带上下文入口 ``perceive_turn``：解指代对象到 ``resolved``；不传 ctx 时与 ``perceive`` 等价。

## 现行判定条件
- ``has_rule_shape``：规范词 ≥ 2，或规范词 ≥ 1 且存在强标识。
- ``is_imperative``：句首命中「必须 / 禁止 / 不得 / 先 / 不要 / 记得」前缀。
- 本层只识别信号；绑定与意图判定在后续 cognition / analysis 层。

## 历史与边界依据
- 边界划在感知层：本层出错只会漏信号，不会下错判断，便于逐项定位。
- ``semantic=True`` 走整轮语义匹配找回应轮次；字面路径只能解 identifier 型指代，
  语义路径补中文名词短语。语义需加载模型，纯规则场景不付该代价。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import lexicon

_NUM = re.compile(r"\d+(?:\.\d+)?")
_STRONG = re.compile(r"[A-Za-z][A-Za-z0-9_.\-]{3,}")


@dataclass(frozen=True)
class Signals:
    """一句话的感知结果。全部字段都可由原文直接复核。"""

    text: str
    norms: frozenset = field(default_factory=frozenset)
    content: frozenset = field(default_factory=frozenset)
    increments: frozenset = field(default_factory=frozenset)
    deixis: frozenset = field(default_factory=frozenset)
    strong: frozenset = field(default_factory=frozenset)
    numbers: frozenset = field(default_factory=frozenset)
    is_question: bool = False
    is_imperative: bool = False

    @property
    def has_rule_shape(self) -> bool:
        """成形的规则句：至少两个规范词，或一个规范词加一个强标识。"""
        return len(self.norms) >= 2 or (len(self.norms) >= 1 and bool(self.strong))


def _hits(text: str, vocab: frozenset, boundary: bool = False) -> frozenset:
    """词面命中。boundary=True 时单字中文词按字边界匹配，避免「反应」里的「应」、
    「刚才」里的「才」误命中；指代词与疑问标记保持子串匹配。"""
    out = set()
    for w in vocab:
        if boundary and len(w) == 1 and "一" <= w <= "鿿":
            if re.search(r"(?<![一-鿿])" + re.escape(w) + r"(?![一-鿿])", text):
                out.add(w)
        elif w in text:
            out.add(w)
    return frozenset(out)


def perceive(text: str) -> Signals:
    """把原句拆成信号。空输入返回空信号，不抛异常。"""
    raw = (text or "").strip()
    if not raw:
        return Signals(text="")

    norms = _hits(raw, lexicon.NORM, boundary=True)
    increments = _hits(raw, lexicon.INCREMENT, boundary=True)
    deixis = _hits(raw, lexicon.DEIXIS)
    strong = frozenset(_STRONG.findall(raw.lower()))
    numbers = frozenset(_NUM.findall(raw))

    content = frozenset(
        c for c in raw
        if c not in lexicon.FUNC and c not in lexicon.NORM
        and c not in lexicon.INCREMENT and c not in lexicon.DEIXIS
        and not c.isspace() and not c.isascii()
    ) | frozenset(w for w in strong if len(w) >= 4)

    is_question = any(q in raw for q in lexicon.QUESTION)
    # 祈使：开头是动词、没有主语标记，或整句无标点但以「先/必须/不」起手
    is_imperative = raw[:2] in ("必须", "禁止", "不得", "先", "不要", "记得")

    return Signals(
        text=raw,
        norms=norms,
        content=content,
        increments=increments,
        deixis=deixis,
        strong=strong,
        numbers=numbers,
        is_question=is_question,
        is_imperative=is_imperative,
    )


@dataclass(frozen=True)
class TurnSignals(Signals):
    """带上下文的感知结果。resolved 只在解出指代对象时非空。"""

    resolved: tuple = ()


def perceive_turn(text: str, ctx=None, semantic: bool = False, matcher=None) -> TurnSignals:
    """带上下文的感知。不传 ctx 时与 perceive() 等价，只是多一个空 resolved。

    这里刻意不判意图：解指错了只会让后面绑错对象，而解指对不对是能逐条
    复核的（resolved 里有 marker 和 target）。把「指代解错」和「意图判错」
    分开暴露，定位问题时才不用猜。

    semantic=True 时走整轮语义匹配，用 bge 找「这句话在回应哪一轮」。
    字面路径只能解 identifier 型指代，语义路径处理中文名词短语。两条路
    并存是因为语义要加载模型，纯规则场景不该为它付这个代价。
    """
    sig = perceive(text)
    base = {f: getattr(sig, f) for f in sig.__dataclass_fields__}
    if ctx is None or not sig.deixis:
        return TurnSignals(**base, resolved=())

    if semantic:
        from .context import ANAPHOR, resolve_semantic

        lex = tuple(ctx.resolve_all(sig.deixis, text))
        ana = tuple(m for m in sig.deixis if m in ANAPHOR)

        # 字面已经强解出来的指代不动它。实测语义覆盖会把它弄坏：
        # 「那 vera 呢」字面解对 vera，语义解成「行完成mcp配置接入客户端」——
        # 短句之间语义都像，bge 分不出哪一轮才是真正在说的那件事。
        # 语义只补字面解不出的那部分。
        weak_ana = tuple(
            m for m in ana
            if not any(r["marker"] == m and not r.get("weak") for r in lex)
        )
        if weak_ana:
            sem, _, _ = resolve_semantic(ctx, weak_ana, text, matcher)
            if sem:
                kept = tuple(r for r in lex if r["marker"] not in weak_ana)
                return TurnSignals(**base, resolved=kept + sem)

        # 「继续」不在 ANAPHOR 里，天然落回字面路径——它要的是未完成事项，
        # 不是语义最像的那一轮。
        return TurnSignals(**base, resolved=lex)

    # 本句自带的实体优先于历史回指：「那 vera 呢」里的 vera 不需要去历史找。
    # 挑哪一个由离指代词的距离决定，不是「最后一个」。
    resolved = tuple(ctx.resolve_all(sig.deixis, text))
    return TurnSignals(**base, resolved=resolved)


def feed(ctx, text: str, role: str = "user", act: str = "", done: bool = True):
    """把一轮对话记进上下文，返回记进去的那条 Turn。

    实体在这里抽，因为抽取要看原文；解指在 perceive_turn 里做，因为解指
    要看历史。两件事分开，改一个不会误伤另一个。
    """
    from .context import Turn, entities_of

    turn = Turn(role=role, text=(text or "").strip(), act=act, entities=entities_of(text), done=done)
    ctx.add(turn)
    return turn