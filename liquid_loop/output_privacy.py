"""输出脱敏（L4 缺口补齐）：模型回复 / 审计记录中的敏感信息识别与替换。

## 输入 / 输出槽位
- ``scrub_text``: 输入字符串，输出 ``(脱敏后字符串, 命中类别列表)``。
- ``scrub_value``: 递归处理 dict / list / str；标量原样返回。

## 现行判定条件
- 覆盖窄口径五类：邮箱、中国大陆手机号、Bearer Token、API Key 前缀、JWT；
- 命中片段替换为 ``[REDACTED:<kind>]``，类别名进入 hits 供审计；
- 未命中的内容不做改写；本模块不判断敏感信息是否“应当出现”，只做确定性替换；
- 与 ``permission_in_memory`` 区分：后者拦截授权语义写入记忆；本模块处理对外 /
  回模型输出侧的敏感字段，方向不同、不可互相替代。

## 历史与边界依据
- 纯标准库、零外部依赖；规则可按部署环境扩充，但封闭类别名需同步测试。
"""
from __future__ import annotations

import re
from typing import Any

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("phone_cn", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    ("bearer_token", re.compile(r"(?i)Bearer\s+[A-Za-z0-9._-]{16,}")),
    (
        "api_key",
        re.compile(
            r"(?i)\b(?:sk|pk|ak)[-_][A-Za-z0-9._-]{12,}"
            r"|\bapi[_-]?key\s*[:=]\s*[\"']?[A-Za-z0-9._-]{12,}"
        ),
    ),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
)


def _record(hits: list[str], kind: str) -> None:
    if kind not in hits:
        hits.append(kind)


def scrub_text(text: str) -> tuple[str, list[str]]:
    """替换文本中的敏感片段；返回 ``(cleaned, hits)``。"""
    cleaned = text
    hits: list[str] = []
    for kind, pattern in _PATTERNS:
        if pattern.search(cleaned):
            _record(hits, kind)
            cleaned = pattern.sub(f"[REDACTED:{kind}]", cleaned)
    return cleaned, hits


def _scrub_mapping(value: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    out: dict[str, Any] = {}
    hits: list[str] = []
    for key, item in value.items():
        cleaned, item_hits = scrub_value(item)
        out[key] = cleaned
        for kind in item_hits:
            _record(hits, kind)
    return out, hits


def _scrub_sequence(value: list[Any]) -> tuple[list[Any], list[str]]:
    out: list[Any] = []
    hits: list[str] = []
    for item in value:
        cleaned, item_hits = scrub_value(item)
        out.append(cleaned)
        for kind in item_hits:
            _record(hits, kind)
    return out, hits


def scrub_value(value: Any) -> tuple[Any, list[str]]:
    """递归脱敏 dict / list / str；其他类型原样返回。"""
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        return _scrub_mapping(value)
    if isinstance(value, list):
        return _scrub_sequence(value)
    return value, []


