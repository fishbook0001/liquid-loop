"""意图识别及认知引擎：感知 → 认知 → 分析，上下文为独立输入通道。

## 模块划分（各自可单独替换、单独测试）
- ``perception`` 感知：抽出可判定信号，不下结论。
- ``cognition`` 认知：把信号对齐到已有记忆，给出绑定与证据。
- ``analysis`` 分析：在绑定关系上判定动作，输出可复核的意图帧。
- ``context`` 上下文：把指代标记解成具体对象（pending / act / entity）。

## 现行判据（零依赖、纯字面）
- ``matcher.StructuralMatcher``：剥出处块与模板 → 取值槽抹成 ``<V>`` → 骨架 bigram Dice；
  ``SIM_FLOOR 0.60`` 判「同一件事」，``SOFT_CEIL 0.66`` 以上才算证据充分；
  结构位变化走 structural_diff 精确判定；判不准返回 None 交上游。
- 带上下文入口 ``perceive_turn(text, ctx)``；不传 ctx 时行为与 ``perceive`` 一致。

## 历史与标定依据
- 上下文是后补输入通道：此前 perception 只拿到一句话，「继续」「那个」无解来自函数签名缺历史，
  不是模型能力问题。
- 最初三层全靠字面重合，18 case 仅对 2 个；字面 Jaccard 在正负例间完全交错
  （supersede 0.000~0.889，非覆写 0.321~0.638），单调字面阈值不可分。
- 2026-12-11 改用 bge-small-zh-v1.5 句向量 + 阈值 0.75，18 case 17/18、TPR 0.917 / TNR 1.000；
  因依赖外部权重违背零 LLM、零向量铁律，2026-12-15 整体下线，embedding 与 llm_matcher 删除。
- 实测 18 case：gate 14/18、analyze 15/18；gate 漏判 C2/C6/C7/C16 记于 tests/test_intent_gate.py
  KNOWN_MISS；analyze 剩 C6/C7/C16（C2 在 STRONG 与 SIM_FLOOR 对齐后修复）。剩余漏判属字面判据
  固有边界，有意保留：方向安全——漏判只多留一条旧记忆，不覆盖。
- 样本量：4317 篇文档挖「语义近、措辞远」配对得 62 对，清洗后 8 对、人工复核约 3 对真改写；
  18 条评测集是这条线所有方法的共同瓶颈，扩样只能靠真实写入链路沉淀。
"""

from .analysis import Act, IntentFrame, analyze
from .anchor_analysis import analyze_corpus, match_row, tokenize_text
from .coupling_gate import evaluate_coupling_gate
from .cognition import Binding, Candidate, bind, margin
from .context import Context, Turn, entities_of
from .normalize import normalize
from .perception import Signals, TurnSignals, feed, perceive, perceive_turn
from .matcher import StructuralMatcher
from .request_profile import (
    MAX_CLARIFY_QUESTIONS,
    DIMENSIONS,
    RequestProfile,
    profile_request,
)
from . import sidecar

__all__ = [
    "Act", "IntentFrame", "analyze",
    "analyze_corpus", "match_row", "tokenize_text",
    "evaluate_coupling_gate",
    "Binding", "Candidate", "bind", "margin",
    "Signals", "TurnSignals", "perceive", "perceive_turn", "feed",
    "Context", "Turn", "entities_of",
    "StructuralMatcher", "normalize",
    "MAX_CLARIFY_QUESTIONS", "DIMENSIONS", "RequestProfile", "profile_request",
    "sidecar",
]