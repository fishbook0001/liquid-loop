"""上下文层：把指代标记解成具体对象，不判意图、不下结论。

## 输入 / 输出槽位
- 输入：指代词标记集合、当前句实体、历史轮次 ``Turn`` 列表与 pending 开放任务。
- 输出：``resolve_all`` 返回解指记录，每条含 ``kind`` 与 ``target``；解不出返回
  ``("none", "")``，不编造对象。
- ``Turn`` 字段：``role``、``text``、``act``、``entities``、``done``。

## 现行判定条件（按确定性排序）
- ``pending``：已确认但未完成的事项（任务状态背书，最硬）。
- ``act``：上一轮的动作类型（判定结果背书，中）。
- ``entity``：上一轮提到的实体（字面抽取，软）。
- 弱推断 kind（``self_zh`` / ``recent``）只是候选，不与上述三档混算。
- 本层解出的对象可追溯到某一条轮次，便于事后核对是解错还是本无指代。

## 历史与边界依据
- ``perceive(text)`` 只拿到一句话，「继续」「那个」的指代缺口来自函数签名，不是模型能力问题；
  上下文由本层补齐。
- 近指优先于回指：本句自带实体比历史片段可信；纯中文长片段按谓词短语处理，不回指成对象。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import lexicon
from .phrases import ANAPHOR, CONTINUE, SAME

# 弱推断的 kind：解出来了，但不足以直接拿去执行。
#   self_zh  纯中文片段被当实体，多半是谓词短语
#   recent   没有任务状态时的「最近一条指令」猜测
#   entity   历史里最后一个实体，可能早已过时
WEAK_KINDS = frozenset({"self_zh", "recent", "entity"})


@dataclass
class Turn:
    """一轮对话的最小记录。只存解指需要的东西，不做全文归档。"""

    role: str                      # user / assistant
    text: str = ""
    act: str = ""                  # 这一轮判出的动作，供「同上」回指
    entities: tuple = ()           # 这一轮提到的可指代对象，按出现顺序
    done: bool = True              # 这一轮交代的事是否已闭环


@dataclass
class Context:
    """对话上下文。turns 满了自动丢最旧的，pending 独立维护。"""

    turns: list = field(default_factory=list)
    pending: list = field(default_factory=list)
    limit: int = 12

    def add(self, turn: Turn) -> None:
        self.turns.append(turn)
        if len(self.turns) > self.limit:
            del self.turns[: len(self.turns) - self.limit]

    def resolve(self, marker: str, current_entities: tuple = ()) -> tuple:
        """把一个指代标记解成 (kind, target)。解不出返回 ("none", "")。

        近指优先于回指：「那 vera 呢」这句话里 vera 自己就出现了，不需要
        回到历史去找。回放 1843 轮真实语料证实了这一点——只往历史找时，
        「那 qwen3.5 呢」会被解成上一轮随便某个片段，「那 omp 呢」甚至解到
        一个拼错的词。本句自带的实体永远比历史片段更可信。
        """
        if marker in ANAPHOR and current_entities:
            ent = current_entities[0]
            # 拆成两档，不合并：含数字/英文的是标识（8790、qwen3.5、omp），
            # 可信；纯中文长片段很可能是「结晶打测试标签」这种谓词短语，
            # 把它回指成一个对象等于把这句话抄一遍，看起来解出了，实际零信息。
            kind = "self_id" if any(c.isdigit() or c.isascii() for c in ent) else "self_zh"
            return (kind, ent)

        if marker in CONTINUE:
            if self.pending:
                return ("pending", self.pending[0])
            # 跳过本身也是「继续」的轮次：连着说三个「继续」，第三个不该
            # 指到第二个「继续」这句话上，那没有信息。
            for t in reversed(self.turns):
                if not t.text or t.text.strip() in CONTINUE or t.text.strip() in SAME:
                    continue
                if not t.done:
                    return ("turn", t.text[:60])
            # 没有任何未完成标记时的弱推断：最近一条有实质内容的指令。
            # 单独给一个 kind，不和 turn 混算——它只是候选，不是状态背书。
            for t in reversed(self.turns):
                if t.text and t.text.strip() not in CONTINUE and t.text.strip() not in SAME:
                    return ("recent", t.text[:60])
            return ("none", "")

        if marker in SAME:
            for t in reversed(self.turns):
                if t.act:
                    return ("act", t.act)
            return ("none", "")

        if marker in ANAPHOR:
            for t in reversed(self.turns):
                if t.entities:
                    return ("entity", t.entities[-1])
            return ("none", "")

        return ("none", "")

    def resolve_all(self, markers, text: str = "") -> list:
        """批量解指。同一个目标被多个标记指到只保留一条。

        先去掉被更长标记包含的短标记：「那个」里的「那」、「这个」里的「这」
        都会各自命中词表，但指向同一个对象，重复解指只会让证据看起来更多。
        """
        uniq = [m for m in markers if not any(m != o and m in o for o in markers)]
        spans = entity_spans(text) if text else ()
        out, seen = [], set()
        for m in sorted(uniq):
            here = nearest_entity(text, m, spans) if text else ""
            kind, target = self.resolve(m, (here,) if here else ())
            if kind == "none" or (kind, target) in seen:
                continue
            seen.add((kind, target))
            out.append({
                "marker": m,
                "kind": kind,
                "target": target,
                # 弱推断不冒充强解指。消费方据此决定是直接用还是先确认。
                # 真实语料回放（1843 轮）里 self_zh 占 56%，绝大多数是
                # 「结晶打测试标签」这类谓词短语，不是可操作对象。
                "weak": kind in WEAK_KINDS,
            })
        return out


# 语气词、体标记、疑问词：切段时当分隔符。这些进了 lexicon.FUNC 会影响
# content 重叠计算，从而动到既有 case 分数，所以单独列。
# 疑问词必须排除：「这是什么情况」里的「什么情况」、「vera 那个怎么样」里的
# 「怎么样」都不是可指代对象，留着会让「这/那个」指到一个问句上。
_ENTITY_STOP = frozenset("吧吗呢啊呀哦呗嘛了的地得着过什么怎如何多少哪否些你我他她")


def entity_spans(text: str) -> tuple:
    """抽可指代对象及其在原文中的起始位置，返回 ((片段, pos), ...)。

    位置是给近指用的：「那 omp 呢也装回来」里离「那」最近的是 omp，
    取「最后一个实体」会拿到「装回来」——那是动作，不是指代对象。
    """
    out, buf, start = [], "", 0
    for i, ch in enumerate(text or ""):
        keep = (
            ("\u4e00" <= ch <= "\u9fa5")
            or ch.isdigit()
            or ("a" <= ch.lower() <= "z")
            or ch in "_.-"
        )
        if keep and ch not in lexicon.FUNC and ch not in lexicon.DEIXIS and ch not in _ENTITY_STOP:
            if not buf:
                start = i
            buf += ch
        else:
            if _is_entity(buf):
                out.append((buf, start))
            buf = ""
    if _is_entity(buf):
        out.append((buf, start))
    return tuple(out)


def entities_of(text: str) -> tuple:
    """抽可指代对象：以功能字为界切段，取长度 >=3 的中文段与英文标识。"""
    return tuple(s for s, _ in entity_spans(text))


def best_turn(ctx, text: str, matcher=None, limit: int = 6):
    """找最像的那一轮历史，返回 (turn, score, margin)。

    字面抽实体只能解 identifier 型指代（vera / qwen3.5 / omp），中文名词
    短语抽不干净——「结晶打测试标签」这种谓词短语会被当成对象。这里换一条
    路：不判断片段是不是名词，直接找「这句话在回应哪一轮」，再从那一轮取
    实体。

    2026-12-15：匹配判据从向量余弦换回字面 bigram Dice（零向量铁律）。
    能力上确实弱了——同义改写认不出来。但这一层只用来**排序候选轮次**，
    最终取哪个实体仍由 resolve_semantic 的强/弱规则决定，排序错一档不会
    直接编出一个不存在的实体。

    limit 是实测加的：全窗口匹配时，一句「那算了」能找到字面上更像但完全
    无关的旧轮。短句之间任何相似度都是噪声，窗口越大噪声越多。
    """
    from .matcher import similarity
    from .semantic import _prep

    cands = [t for t in ctx.turns if t.text and t.entities][-limit:]
    if not cands:
        return None, 0.0, 0.0

    body = _prep(text)
    scored = sorted(
        ((similarity(body, _prep(t.text)), t) for t in cands),
        key=lambda x: -x[0],
    )
    top = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0.0
    return top[1], top[0], top[0] - second


class _MatcherPool:
    """进程内共享一个判定器。现在它无状态、无权重，共享只为少构造一次。"""

    _m = None

    def get(self):
        if self._m is None:
            from .matcher import StructuralMatcher

            self._m = StructuralMatcher()
        return self._m


_MATCHER_POOL = _MatcherPool()


def _strong_target(s: str) -> bool:
    """标识型目标才算强解指：数字或英文。纯中文片段一律弱。"""
    return any(c.isdigit() for c in s) or any("a" <= c.lower() <= "z" for c in s)


def resolve_semantic(ctx, markers, text: str, matcher=None):
    """整轮语义解指。返回 (resolved 列表, 最高分, margin)。

    和字面解指的关键区别：目标来自「最像的那一轮」的实体池，而不是本句
    片段。本句片段只在整轮匹配失败时才回退去用。

    强/弱仍按目标本身的形态判，不按相似度判。相似度高只说明「找对了那一
    轮」，不说明「从那一轮取出来的片段就是名词」——bge 不理解语法，这一
    点不能用分数糊过去。

    margin 一起返回，因为相似度接近时不该硬选一个——两个候选都像，说明
    这句话本身有歧义，硬选等于编。
    """
    turn, score, margin = best_turn(ctx, text, matcher)
    if turn is None or not turn.entities:
        return (), score, margin

    uniq = [m for m in markers if not any(m != o and m in o for o in markers)]
    target = turn.entities[0]
    out = []
    for m in sorted(uniq):
        out.append({
            "marker": m,
            "kind": "semantic",
            "target": target,
            "weak": not _strong_target(target),
            "score": round(score, 3),
            "margin": round(margin, 3),
            "turn": turn.text[:40],
        })
    return tuple(out), score, margin


def nearest_entity(text: str, marker: str, spans=None) -> str:
    """离 marker 最近的实体：优先取 marker 之后的，其次之前的。

    「那 vera 呢」vera 在后 → 取 vera。
    「vera 那个怎么样」vera 在前 → 取 vera。
    都没有返回空串。
    """
    spans = entity_spans(text) if spans is None else spans
    if not spans:
        return ""
    at = text.find(marker)
    if at < 0:
        first_entity: str = spans[-1][0]
        return first_entity
    after = [(s, p) for s, p in spans if p >= at]
    if after:
        after_entity: str = after[0][0]
        return after_entity
    before = [(s, p) for s, p in spans if p < at]
    return before[-1][0] if before else ""


def _is_entity(s: str) -> bool:
    if len(s) < 2:
        return False
    # 带数字的段几乎一定是标识（8790 / 4B / Qwen3.5），不受长度限制
    if any(ch.isdigit() for ch in s):
        return True
    return len(s) >= 3