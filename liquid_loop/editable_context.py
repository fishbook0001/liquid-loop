"""可编辑上下文镜像：暴露受保护前缀之后的轮次。

## 输入 / 输出槽位
- 输入：上下文轮次序列；输出按角色头解析回的消息；解析失败抛 ContextParseError。

## 现行判定条件
- 纯函数、零外部依赖；工具调用与工具结果必须配对，不配对直接拒绝（避免悬空上下文）。

## 历史与边界依据
- 蒸馏 Context Language Models / 军师 #05 candidate01。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

HEADER_RE = r"^\[\[CTX_TURN\s+(\d+)\s+role=([A-Za-z]+)\]\]\s*$"


class ContextParseError(ValueError):
    """镜像无法解析，或工具调用/结果不配对。"""


@dataclass(frozen=True)
class ContextMirror:
    """可编辑上下文镜像：文本、受保护片段与模板。"""
    text: str
    protected: tuple[dict, ...]
    templates: tuple[dict, ...] = field(default_factory=tuple)

    def reconcile(self, edited: str) -> list[dict]:
        return reconcile(edited, self.protected, self.templates)


def _content_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict):
                if "text" in part:
                    parts.append(str(part["text"]))
                elif part.get("type") == "text":
                    parts.append(str(part.get("text", "")))
            else:
                parts.append(str(part))
        return "".join(parts)
    return str(content)


def _render_turn(msg: dict, n: int) -> str:
    role = str(msg.get("role", "user"))
    body = _content_text(msg.get("content"))
    if msg.get("tool_calls"):
        calls = []
        for tc in msg["tool_calls"]:
            fn = tc.get("function", {}) if isinstance(tc, dict) else {}
            calls.append(
                "[TOOL_CALL id=%s name=%s args=%s]"
                % (
                    tc.get("id", ""),
                    fn.get("name", ""),
                    json.dumps(fn.get("arguments", ""), ensure_ascii=False, sort_keys=True),
                )
            )
        body = (body + "\n" if body else "") + "\n".join(calls)
    if msg.get("tool_call_id"):
        body = "[TOOL_RESULT id=%s]\n%s" % (msg.get("tool_call_id"), body)
    return f"[[CTX_TURN {n} role={role}]]\n{body}".rstrip()


def mirror_context(messages: list[dict], protect: int = 2) -> ContextMirror:
    """把 messages[protect:] 渲染成可编辑文本；前缀逐字保留。"""
    if protect < 0:
        raise ValueError("protect must be >= 0")
    protected = tuple(dict(m) for m in messages[:protect])
    templates = tuple(dict(m) for m in messages[protect:])
    parts = [_render_turn(m, i + 1) for i, m in enumerate(templates)]
    return ContextMirror("\n\n".join(parts), protected, templates)


def _parse_sections(text: str) -> list[tuple[int, str, str]]:
    sections: list[tuple[int, str, str]] = []
    cur: tuple[int, str, list[str]] | None = None
    for line in text.splitlines():
        import re
        m = re.match(HEADER_RE, line)
        if m:
            if cur is not None:
                sections.append((cur[0], cur[1], "\n".join(cur[2]).strip()))
            cur = (int(m.group(1)), m.group(2).lower(), [])
        elif cur is not None:
            cur[2].append(line)
    if cur is not None:
        sections.append((cur[0], cur[1], "\n".join(cur[2]).strip()))
    if not sections and text.strip():
        raise ContextParseError("no CTX_TURN headers")
    return sections


def _validate_pairs(messages: list[dict]) -> None:
    pending: set[str] = set()
    for m in messages:
        if m.get("role") == "assistant":
            for tc in m.get("tool_calls") or []:
                cid = str(tc.get("id") or "")
                if not cid:
                    raise ContextParseError("tool_call missing id")
                pending.add(cid)
        elif m.get("role") == "tool":
            cid = str(m.get("tool_call_id") or "")
            if not cid or cid not in pending:
                raise ContextParseError(f"tool_result without matching call: {cid!r}")
            pending.discard(cid)
    if pending:
        raise ContextParseError(f"tool_call without result: {sorted(pending)}")


def _strip_render_markers(body: str, role: str) -> str:
    lines = body.splitlines()
    if role == "tool" and lines and lines[0].startswith("[TOOL_RESULT id="):
        lines = lines[1:]
    if role == "assistant":
        lines = [ln for ln in lines if not ln.startswith("[TOOL_CALL id=")]
    return "\n".join(lines).strip()


def reconcile(
    edited: str,
    protected: list[dict] | tuple[dict, ...],
    templates: list[dict] | tuple[dict, ...] | None = None,
) -> list[dict]:
    """解析编辑后的镜像；有模板时保留 tool_calls / tool_call_id 等结构字段。"""
    sections = _parse_sections(edited)
    out = [dict(m) for m in protected]
    tpl = list(templates or [])
    for idx, role, body in sections:
        t = tpl[idx - 1] if 0 < idx <= len(tpl) else {}
        msg = dict(t)
        msg["role"] = "assistant" if role == "assistant" else ("tool" if role == "tool" else "user")
        msg["content"] = _strip_render_markers(body, msg["role"])
        out.append(msg)
    _validate_pairs(out)
    return out
