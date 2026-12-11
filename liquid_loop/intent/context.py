"""上下文层：给感知补上「这句话在指什么」。

感知层能看到「继续」这个词，但看不到它在继续什么——因为 `perceive(text)`
只拿到一句话，指代的天生缺口不在模型能力，在函数签名。

这一层只做一件事：把指代标记解开成具体对象。它不判意图、不下结论、
不猜用户想干什么——那是分析层的事。解出来的东西一律可追溯到某一条轮次，
便于事后核对是解错了还是本来就没有指代对象。

指代对象只有三种来源，按确定性排序：
  pending  已确认但未完成的事项（最硬：有任务状态做背书）
  act      上一轮的动作类型（中：有判定结果做背书）
  entity   上一轮提到的实体（软：只是字面抽取）
解不出来就返回 none，不编造。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import lexicon

# 承接未完成事项
CONTINUE = frozenset("""
继续 接着 下一步 然后 再来 往下 往下走 接着做 继续做 往下推进
""".split())

# 重复上一轮的做法
SAME = frozenset("""
同上 照旧 还是那个 一样 同样 照这个 按这个来
""".split())

# 需要回指到具体对象
ANAPHOR = frozenset("""
这个 那个 它 它们 这 那 上面 上述 前面 刚才 之前说的 那个东西 此 该
""".split())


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

    def resolve(self, marker: str) -> tuple:
        """把一个指代标记解成 (kind, target)。解不出返回 ("none", "")。"""
        if marker in CONTINUE:
            if self.pending:
                return ("pending", self.pending[0])
            for t in reversed(self.turns):
                if not t.done and t.text:
                    return ("turn", t.text[:60])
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

    def resolve_all(self, markers) -> list:
        """批量解指。同一个目标被多个标记指到只保留一条。

        先去掉被更长标记包含的短标记：「那个」里的「那」、「这个」里的「这」
        都会各自命中词表，但指向同一个对象，重复解指只会让证据看起来更多。
        """
        uniq = [m for m in markers if not any(m != o and m in o for o in markers)]
        out, seen = [], set()
        for m in sorted(uniq):
            kind, target = self.resolve(m)
            if kind == "none" or (kind, target) in seen:
                continue
            seen.add((kind, target))
            out.append({"marker": m, "kind": kind, "target": target})
        return out


# 语气词与体标记：切段时当分隔符。语气词不进 lexicon.FUNC，因为 FUNC 参与
# content 重叠计算，改它会动到既有 18 case 的分数；这里只影响实体抽取。
_ENTITY_STOP = frozenset("吧吗呢啊呀哦呗嘛了的地得着过")


def entities_of(text: str) -> tuple:
    """抽可指代对象：以功能字为界切段，取长度 >=3 的中文段与英文标识。

    这不是分词，是「切出足够长、不像虚词的片段」。切粗了无非是多几个候选，
    切细了会漏——所以宁可粗。真正的语义归一层在认知层。

    门槛定 3 而不是 2：两字段绝大多数是动词短语（「修好」「跑通」「记录」），
    把它们当成可指代对象会让「那个」指到一句动作上，比解不出来更糟。
    带数字或英文的段不受长度限制（「8790」是四个字符，也可能是三个）。
    """
    out, buf = [], ""
    for ch in text or "":
        keep = (
            ("\u4e00" <= ch <= "\u9fa5")
            or ch.isdigit()
            or ("a" <= ch.lower() <= "z")
            or ch in "_.-"
        )
        if keep and ch not in lexicon.FUNC and ch not in lexicon.DEIXIS and ch not in _ENTITY_STOP:
            buf += ch
        else:
            if _is_entity(buf):
                out.append(buf)
            buf = ""
    if _is_entity(buf):
        out.append(buf)
    return tuple(out)


def _is_entity(s: str) -> bool:
    if len(s) < 2:
        return False
    # 带数字的段几乎一定是标识（8790 / 4B / Qwen3.5），不受长度限制
    if any(ch.isdigit() for ch in s):
        return True
    return len(s) >= 3