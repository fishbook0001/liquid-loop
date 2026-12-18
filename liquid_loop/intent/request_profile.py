"""请求画像层：把一句粗需求拆成九个意图维度，标出缺失项并约束追问次数。

## 输入 / 输出槽位
- 输入：用户原文 ``text``；``known`` 为上游已解析维度（非空值即视为该维度满足）。
- 输出 ``RequestProfile``：``text``、``filled``、``missing``、``questions``；``complete`` = 无缺失维度。
- 九维度：task / target_tool / output_format / constraints / input / context / audience /
  success_criteria / examples。

## 现行判定条件
- 维度满足：``known`` 非空，或文本命中该维度检测词集合；否则计入 ``missing``。
- 追问清单只覆盖缺失维度，长度 ≤ ``MAX_CLARIFY_QUESTIONS(3)``，不进入无限重问循环。
- 检测词是「字面命中标记」：命中只表示存在字面依据，不等于该维度已有非空取值（满足条件见上条）。

## 历史与边界依据
- 来源对照：军师调研 q_20261217_1247（nidhinjs/prompt-master 九维表 + 追问上限）；本地只取两条可审计原则。
- 边界：本模块不判意图类别、不绑定记忆、不生成提示词；只读完整性核对；字面关键词判据，零 LLM、零向量；
  漏标优于把模糊词硬判成已满足。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

#: 单次澄清追问的上限（对应上游硬规则 ≤3）。
MAX_CLARIFY_QUESTIONS = 3

#: 九个维度，顺序与上游 SKILL.md 意图表一致。
DIMENSIONS: tuple[str, ...] = (
    "task",
    "target_tool",
    "output_format",
    "constraints",
    "input",
    "context",
    "audience",
    "success_criteria",
    "examples",
)

DIMENSION_LABELS: dict[str, str] = {
    "task": "具体动作",
    "target_tool": "目标工具",
    "output_format": "输出形态",
    "constraints": "约束边界",
    "input": "输入材料",
    "context": "上下文背景",
    "audience": "受众",
    "success_criteria": "成功判据",
    "examples": "参考样例",
}

#: 每个维度的字面命中标记（检测词，不是禁止规则）。命中只提供字面依据；只收可判定、
#: 可复核的词面，不加同义词自动扩展。
_MARKERS: dict[str, frozenset[str]] = {
    "task": frozenset({
        "帮我", "写", "做", "生成", "重构", "修复", "查", "分析", "部署",
        "设置", "执行", "跑", "整理", "build", "write", "fix", "analyze",
        "deploy", "refactor", "run",
    }),
    "target_tool": frozenset({
        "claude", "chatgpt", "cursor", "copilot", "windsurf", "bolt", "v0",
        "lovable", "devin", "perplexity", "midjourney", "stable diffusion",
        "comfyui", "sora", "runway", "elevenlabs", "zapier", "make",
    }),
    "output_format": frozenset({
        "列表", "表格", "代码", "文件", "json", "markdown", "步骤", "清单",
        "图片", "视频", "大纲", "报告", "提示词", "list", "table", "code",
        "file", "image", "video",
    }),
    "constraints": frozenset({
        "必须", "不得", "禁止", "不要", "只能", "边界", "限制", "前提",
        "条件", "避免", "不得超过", "must", "only", "never", "avoid",
        "constraint",
    }),
    "input": frozenset({
        "链接", "文件", "截图", "附件", "上文", "之前", "刚才", "清单",
        "参考资料", "url", "file", "attachment", "screenshot",
    }),
    "context": frozenset({
        "继续", "之前", "刚才", "那个", "项目", "历史", "上一轮", "背景",
        "上下文", "previous", "history", "background",
    }),
    "audience": frozenset({
        "用户", "读者", "开发者", "程序员", "领导", "小白", "新手",
        "技术人员", "受众", "audience", "developer", "beginner",
    }),
    "success_criteria": frozenset({
        "成功", "验收", "达标", "判据", "标准", "要求", "完成定义", "指标",
        "success", "criterion", "criteria", "accept", "standard",
    }),
    "examples": frozenset({
        "例如", "比如", "样例", "示例", "参考图", "参考样例", "e.g.",
        "example", "sample",
    }),
}

_QUESTIONS: dict[str, str] = {
    "task": "你要完成的具体动作是什么？",
    "target_tool": "这段提示词最终给哪个 AI 工具或客户端使用？",
    "output_format": "期望的输出形态（列表 / 表格 / 代码 / 文件等）是什么？",
    "constraints": "有哪些必须遵守或禁止的边界条件？",
    "input": "需要随提示词提供哪些材料或上下文？",
    "context": "这件事处于什么项目背景或历史决策之下？",
    "audience": "输出给谁看，技术水平如何？",
    "success_criteria": "怎样算完成，可核对的成功判据是什么？",
    "examples": "有没有可参考的样例输入输出？",
}


@dataclass(frozen=True)
class RequestProfile:
    """一句需求的维度完整性结果。全部字段可由原文或 known 填充复核。"""

    text: str
    filled: tuple[str, ...] = field(default_factory=tuple)
    missing: tuple[str, ...] = field(default_factory=tuple)
    questions: tuple[str, ...] = field(default_factory=tuple)

    @property
    def complete(self) -> bool:
        """九个维度是否都已满足（文本命中或调用方显式提供）。"""
        return not self.missing


def _hit(text_lower: str, markers: frozenset[str]) -> bool:
    """子串命中，不做词边界切分；命中不足时漏标，不把模糊词判为已满足；边界由调用方知晓。"""
    return any(m in text_lower for m in markers)


def profile_request(text: str, known: Mapping[str, str] | None = None) -> RequestProfile:
    """核对一句需求的九个意图维度，返回已满足 / 缺失维度与追问清单。

    `known` 是上游已解析出的维度（如目标工具已由路由层确定）；非空值即视为
    该维度已满足，不再要求文本命中标记。维度名不在 DIMENSIONS 内的键被忽略。

    追问清单只覆盖缺失维度，且长度不超过 MAX_CLARIFY_QUESTIONS。
    """
    raw = (text or "").strip()
    text_lower = raw.lower()
    known = known or {}

    filled: list[str] = []
    missing: list[str] = []
    for dim in DIMENSIONS:
        supplied = str(known.get(dim) or "").strip()
        if supplied or _hit(text_lower, _MARKERS[dim]):
            filled.append(dim)
        else:
            missing.append(dim)

    questions = tuple(_QUESTIONS[dim] for dim in missing[:MAX_CLARIFY_QUESTIONS])
    return RequestProfile(
        text=raw,
        filled=tuple(filled),
        missing=tuple(missing),
        questions=questions,
    )
