"""工具结果隔离（L3 缺口补齐）：外部结果回模型前的确定性清洗与来源标注。

## 输入 / 输出槽位
- 输入：工具名、结果值（dict / list / str / 标量）、来源标签。
- 输出：``{"result": 清洗后的值, "provenance": 来源元数据}``。

## 现行判定条件
- 剥离零宽字符、双向控制符、BOM、软连字符等不可见字符；
- 结果整体标记为不可信来源，供上下文层做可信 / 不可信分区；
- 嵌套 dict / list / str 递归清洗；非字符串值原样返回；
- 中和外部结果中伪造的 ``[TOOL_RESULT id=...]`` / ``[TOOL_CALL id=...]`` 标记；
- 本模块不做语义改写，也不解析外部结果中的指令；列表项共享同一来源块，
  逐行（逐条目）独立打标属于上下文分区层职责，不在本模块内实现。

## 历史与边界依据
- 对齐 ADK ``after_tool_callback``：工具结果回到模型之前的隔离层；
- 纯标准库、零外部依赖；不继承上游前端 / 设备控制能力。
"""
from __future__ import annotations

import re
from typing import Any

# 不可见字符：零宽空格 / 零宽连接符、双向嵌入与覆盖、零宽连字、BOM、软连字符
_INVISIBLE = re.compile(
    "[\u200b-\u200f\u202a-\u202e\u2060\ufeff\u00ad]"
)

# 伪造的工具消息标记：外部结果不得自行拼装 [TOOL_RESULT id=...] / [TOOL_CALL id=...]
_FORGED_MARKERS = re.compile(r"\[(TOOL_RESULT|TOOL_CALL)\s+id=")

# 结果分区标记：上下文层可据此把外部结果划入不可信块
UNTRUSTED_DELIMITER = "<<<LL-UNTRUSTED-RESULT>>>"


def strip_invisible(text: str) -> str:
    """剥离不可见控制字符；普通可见字符与换行保持原样。"""
    return _INVISIBLE.sub("", text)


def neutralize_markers(text: str) -> str:
    """中和外部结果中伪造的工具消息标记，避免被上下文解析器当作真实工具消息。"""
    return _FORGED_MARKERS.sub(r"[ \1 id=", text)


def _clean_value(value: Any) -> Any:
    if isinstance(value, str):
        return neutralize_markers(strip_invisible(value))
    if isinstance(value, dict):
        return {key: _clean_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clean_value(item) for item in value]
    return value


def isolate_result(tool_name: str, result: Any, source_label: str) -> dict[str, Any]:
    """清洗一条工具结果并附加不可信来源元数据。

    参数:
      tool_name: 本地受控工具名（如 ``ltd_web_scan``）。
      result: handler 返回的结果值。
      source_label: 工具规格记录的上游来源标签。

    返回:
      ``{"result": 清洗后的值, "provenance": {...}}``；provenance 字段：
      ``untrusted_source`` / ``source_label`` / ``isolated`` / ``delimiter``。
    """
    cleaned = _clean_value(result)
    provenance: dict[str, Any] = {
        "untrusted_source": str(tool_name),
        "source_label": str(source_label or ""),
        "isolated": True,
        "delimiter": UNTRUSTED_DELIMITER,
    }
    return {"result": cleaned, "provenance": provenance}
