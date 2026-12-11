"""意图识别及认知引擎。

三层，各自可单独替换、单独测试：
  perception  感知 —— 抽出可判定信号，不下结论
  cognition   认知 —— 把信号对齐到已有记忆，给出绑定与证据
  analysis    分析 —— 在绑定关系上判定动作，输出可复核的意图帧

判据沿革（重要）：最初三层全部靠字面重合，18 个 case 只对 2 个，C4/C15/C18
会被误判成覆写——那等于误删真实记忆。实测字面 Jaccard 在正负例间完全交错
（supersede 0.000~0.889，非覆写 0.321~0.638），任何单调字面阈值都不可分。

现在的主判据：
  normalize（技术同义归一，补 24M 模型不具备的领域等价知识）
  → bge-small-zh-v1.5 句向量（mean pooling 按 attention_mask 加权）
  → 阈值 0.75，判不准一律 append

实测 18 case 17/18，TPR 0.917 / TNR 1.000；从液环文档 2422 条规则句里挖出的
62 对真实同规则双表述，62/62 通过阈值。唯一漏判 C7（报告 vs 对外文书）属 24M
模型的词义边界，且漏判方向安全——只多留一条旧记忆，不覆盖。
"""

from .analysis import Act, IntentFrame, analyze
from .cognition import Binding, Candidate, bind, margin
from .normalize import normalize
from .perception import Signals, perceive
from .semantic import SemanticMatcher

__all__ = [
    "Act", "IntentFrame", "analyze",
    "Binding", "Candidate", "bind", "margin",
    "Signals", "perceive",
    "SemanticMatcher", "normalize",
]