"""感知层：从一句话里抽出可观测信号。

这一层不理解语义，只做识别。它的产物是「这句话里有哪些可判定的东西」，
不含任何结论 —— 结论在分析层。边界刻意划在这里：感知层出错只会漏信号，
不会下错判断，便于逐项定位。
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


def _hits(text: str, vocab: frozenset) -> frozenset:
    return frozenset(w for w in vocab if w in text)


def perceive(text: str) -> Signals:
    """把原句拆成信号。空输入返回空信号，不抛异常。"""
    raw = (text or "").strip()
    if not raw:
        return Signals(text="")

    norms = _hits(raw, lexicon.NORM)
    increments = _hits(raw, lexicon.INCREMENT)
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