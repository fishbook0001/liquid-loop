"""Tool Self-Report 协议（蒸馏自 LC_460 VIVA·喂 mobile-mcp 模式）。

mobile-mcp 洞察 (LC_460):
  - mobile-mcp 通过 accessibility tree 读 UI,工具"自报告"参数与状态
  - 目标: 服务端 Agent 同样公开工具 schema + 版本 + 参数边界,便于 LLM 正确调用
  
液环适配:
  - ToolDef dataclass: {name, description, parameters, returns, risk, version}
  - ToolRegistry: 中心注册表,支持动态注册/卸载
  - LLM-ready schema export: 输出为 JSON,可直接注入 system prompt
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ToolDef:
    name: str
    description: str
    parameters: dict = field(default_factory=dict)       # JSON Schema-like
    returns: str = ""                                    # 返回类型描述
    risk: str = "low"                                    # low | medium | high
    version: str = "1.0.0"
    registered_at: str = ""
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
            "returns": self.returns,
            "risk": self.risk,
            "version": self.version,
            "registered_at": self.registered_at,
        }


class ToolRegistry:
    """中心工具注册表（支持热插拔）。"""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDef] = {}

    def register(self, tool: ToolDef) -> None:
        if not tool.registered_at:
            tool.registered_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self._tools[tool.name] = tool

    def unregister(self, name: str) -> bool:
        return self._tools.pop(name, None) is not None

    def get(self, name: str) -> ToolDef | None:
        return self._tools.get(name)

    def list_tools(self) -> list[ToolDef]:
        return list(self._tools.values())

    def export_schema(self) -> str:
        """导出 LLM 可直接消费的 schema（JSON,可作为 tool list 注入 system prompt）。"""
        return json.dumps(
            {"tools": [t.to_dict() for t in self._tools.values()]},
            ensure_ascii=False, indent=2)

    def summary(self) -> dict:
        return {
            "total": len(self._tools),
            "by_risk": {
                risk: sum(1 for t in self._tools.values() if t.risk == risk)
                for risk in ("low", "medium", "high")
            },
        }

    def validate_params(self, name: str, params: dict) -> list[str]:
        """校验调用参数是否符合 schema（参数名+类型基础检查）。"""
        tool = self._tools.get(name)
        if not tool:
            return [f"unknown tool: {name}"]
        errors = []
        for key, val in params.items():
            if key not in tool.parameters:
                continue
            expected = tool.parameters[key].get("type", "string")
            if expected == "integer" and not isinstance(val, int):
                errors.append(f"{name}.{key}: expected integer, got {type(val).__name__}")
            elif expected == "number" and not isinstance(val, (int, float)):
                errors.append(f"{name}.{key}: expected number, got {type(val).__name__}")
            elif expected == "string" and not isinstance(val, str):
                errors.append(f"{name}.{key}: expected string, got {type(val).__name__}")
        return errors


# ── 预设工具集（液环已有能力） ───────────────────────────────────────────────
def _build_default_registry() -> ToolRegistry:
    reg = ToolRegistry()
    defaults = [
        ToolDef(name="memory_write",
                description="Write a memory entry with ExactSource (file, range, hash).",
                parameters={
                    "summary": {"type": "string", "required": True},
                    "source": {"type": "object", "required": True},
                    "tags": {"type": "array"},
                },
                returns="ticket_id string",
                risk="low"),
        ToolDef(name="memory_recall",
                description="Recall relevant memories by keyword or vector similarity.",
                parameters={"query": {"type": "string"}, "limit": {"type": "integer"}},
                returns="list of memory entries",
                risk="low"),
        ToolDef(name="topic_derive",
                description="Auto-cluster anchors into topics via Jaccard grouping.",
                parameters={"min_sim": {"type": "number"}, "min_cluster": {"type": "integer"}},
                returns="list of topic clusters",
                risk="low"),
        ToolDef(name="access_sweep",
                description="7-day access frequency sweep (promote/demote/archive).",
                parameters={"dry_run": {"type": "boolean"}},
                returns="sweep report dict",
                risk="medium"),
        ToolDef(name="crypto_init",
                description="Generate age passphrase in Keychain.",
                parameters={},
                returns="ok bool",
                risk="low"),
    ]
    for t in defaults:
        reg.register(t)
    return reg


_default_registry: ToolRegistry | None = None


def get_registry() -> ToolRegistry:
    global _default_registry
    if _default_registry is None:
        _default_registry = _build_default_registry()
    return _default_registry
