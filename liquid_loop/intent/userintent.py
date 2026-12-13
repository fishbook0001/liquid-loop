"""用户意图类别——这是「人对 AI 助手说话」的意图，不是客服意图。

为什么另立一套，不复用 ATIS/CLINC 那套：

  现有意图识别数据集几乎全是任务型对话（订票、查余额），意图是「用户想
  办哪件事」。而这里要判的是「用户想让我干什么」——执行、纠正、继续、
  确认、追加、抱怨。同一个 10 字短句，在客服里是查询，在这里可能是纠正
  或抗议。硬套会得到 0% 的迁移效果（实测过，不在本文件）。

  另一个原因：ATIS 每句都自带完整语义对象（"从波士顿到纽约的航班"），
  这里的真实语料大量是「继续」「好」「装」「A」——零指代、零对象。判定
  依据只能是上下文与语用，不是句子内容。

类别的来源：1843 轮真实语料分层抽样后手工归纳，十类覆盖了全部样本，没有
出现归不进去的。exemplar 全部是原话，没有编造。
"""

from __future__ import annotations

from enum import Enum


class UserIntent(str, Enum):
    EXECUTE = "execute"      # 下达动作：全量执行、重跑、帮我设置好
    CONTINUE = "continue"    # 推进未完事项：继续、做、修好吧
    CONFIRM = "confirm"      # 认可既有方案：好、接受、批准
    CORRECT = "correct"      # 纠正前述理解：不是…是…、偏差有但不大
    EXPAND = "expand"        # 在原方案上追加：然后…、补充…、适当拓宽
    QUERY = "query"          # 要信息：进度、为什么、能不能
    DISCUSS = "discuss"      # 征询判断：要不要、你觉得、需要吗
    RESET = "reset"          # 撤回或中止：算了、不用了、停
    META = "meta"            # 改工作方式：深度打扫战场、形成制度、记录教训
    SOURCE = "source"        # 投料：抖音链接、文件、外部素材


# 每类 4-6 条真实原话。少于 4 条 prototype 不稳，多于 6 条开始互相污染
# （EXECUTE 和 CONTINUE 的边界本来就模糊，exemplar 一多就互相吃）。
EXEMPLARS: dict[UserIntent, tuple[str, ...]] = {
    UserIntent.EXECUTE: (
        "这些方向全量执行",
        "你帮我全部设置好",
        "你自动化处理执行啊",
        "对816和817重跑调研",
        "全量优化",
        "把引擎设为常驻状态",
    ),
    UserIntent.CONTINUE: (
        "继续",
        "继续执行",
        "修好吧",
        "做",
        "接着来",
    ),
    UserIntent.CONFIRM: (
        "好",
        "好的",
        "接受你的建议",
        "批准落+蒸",
        "接受你的意见",
    ),
    UserIntent.CORRECT: (
        "我不是对赛事有兴趣 我是对分析工具有兴趣",
        "不用 你的判断偏差有但不大 以后注意严谨性",
        "不对 我是说记忆治理",
        "修正：不要动 Act",
    ),
    UserIntent.EXPAND: (
        "接受你的建议 然后ai搜索及agent索引底座关注度升级",
        "补充 意图识别及认知引擎",
        "适当拓宽我的学习内容偏好",
        "另外把这一点也加进去",
    ),
    UserIntent.QUERY: (
        "进度",
        "你大致能了解与vera之间的差距了吗",
        "这是什么情况",
        "为什么",
        "现在什么状态",
    ),
    UserIntent.DISCUSS: (
        "你要不要再对齐一下你自有的军师调研",
        "需要吗",
        "你觉得呢",
        "这个方案可行吗",
    ),
    UserIntent.RESET: (
        "算了",
        "不用了",
        "停",
        "先这样",
        "放弃这个方向",
    ),
    UserIntent.META: (
        "深度打扫战场",
        "每打开10个标签就启动关闭标签页",
        "形成固定更新与统一版本号制度",
        "记录教训",
        "优雅执行 收口无残留",
    ),
    UserIntent.SOURCE: (
        "0.02 复制打开抖音，看看【Agent创世纪的作品】",
        "1.20 复制打开抖音 看看这个视频",
        "这个链接你看一下",
        "上传了一个文件 你看看",
    ),
}

ALL = tuple(UserIntent)

# 原型缓存：10 类 × 5 句 = 50 次 embed，只用算一次。老机器上这一步是主要
# 开销，重复算会拖到秒级。
_PROTO: dict = {}

# 温度。bge 的余弦集中在 0.3~0.8 之间，不平移直接 softmax 会得到接近均匀
# 的分布，保形集合永远是全集。0.05 是让 top1 与其余拉开约一个数量级的位置，
# 不是调出来的最优值——这里没有验证集可调，写死并说明来源。
TEMP = 0.05


def prototypes(matcher=None):
    """每类 exemplar 的归一化均值向量。"""
    if "v" in _PROTO:
        return _PROTO["v"]

    if matcher is None:
        from .context import _MATCHER_POOL

        matcher = _MATCHER_POOL.get()

    out = {}
    for k, exs in EXEMPLARS.items():
        acc = None
        for e in exs:
            v = matcher.embed(e)
            acc = v if acc is None else acc + v
        acc = acc / float(len(exs))
        out[k.value] = acc / acc.norm()
    _PROTO["v"] = out
    return out


def classify(text: str, matcher=None) -> dict:
    """返回 {类别: 概率}，和为 1。原型分类，不训练。"""
    import math

    if matcher is None:
        from .context import _MATCHER_POOL

        matcher = _MATCHER_POOL.get()

    p = prototypes(matcher)
    v = matcher.embed(text)

    logits = {k: float(v @ pv) / TEMP for k, pv in p.items()}
    mx = max(logits.values())
    ex = {k: math.exp(s - mx) for k, s in logits.items()}
    z = sum(ex.values())
    return {k: e / z for k, e in ex.items()}


def prototype_similarity(text: str, matcher=None) -> dict[str, float]:
    """语句与各原型的余弦相似度（softmax 之前的原始分数），供 OOD 判定使用。

    只返回相似度，不做温度缩放；排序与阈值裁定由调用方完成。
    """
    if matcher is None:
        from .context import _MATCHER_POOL

        matcher = _MATCHER_POOL.get()

    p = prototypes(matcher)
    v = matcher.embed(text)
    return {k: float(v @ pv) for k, pv in p.items()}


def label_of(text: str) -> str:
    """人读用的中文名，只用于报告，不参与计算。"""
    return {
        "execute": "执行", "continue": "继续", "confirm": "确认",
        "correct": "纠正", "expand": "追加", "query": "询问",
        "discuss": "征询", "reset": "撤回", "meta": "元指令",
        "source": "投料",
    }[text]