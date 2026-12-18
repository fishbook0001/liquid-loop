"""工具自报告协议：工具 schema / 版本 / 参数边界对外公开。

## 输入 / 输出槽位
- ``ToolDef``：name、description、parameters、returns、risk、version；``ToolRegistry`` 中心注册表，支持动态注册 / 卸载；schema 导出为 JSON，可直接注入 system prompt。

## 现行判定条件
- 服务端 Agent 公开工具 schema + 版本 + 参数边界，便于 LLM 正确调用。

## 历史与边界依据
- 蒸馏 LC_460 VIVA · mobile-mcp 模式；mobile-mcp 通过 accessibility tree 读 UI、工具自报告参数与状态。
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field

SURFACES = ("units", "tools", "code")


class UnknownToolError(KeyError):
    """按名字渲染动作面时工具不存在。"""


class UnsupportedSurfaceError(ValueError):
    """动作面不受支持：显式拒绝，禁止静默降级。"""


def normalize_args(args: dict | None) -> dict:
    """调用参数的确定性规范化（去 None、键排序、JSON 可序列化）。"""
    return json.loads(json.dumps(args or {}, ensure_ascii=False, sort_keys=True, default=str))


@dataclass
class ToolDef:
    """工具定义：名称、描述、参数、返回、风险、版本与注册元数据。"""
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

    # ── 三动作面渲染（蒸馏 RoboAgentLab，军师 #03） ───────────────────
    def schema_digest(self, name: str) -> str:
        """工具定义的稳定指纹：三面等价断言的锚。"""
        tool = self._tools.get(name)
        if tool is None:
            raise UnknownToolError(name)
        payload = json.dumps(tool.to_dict(), ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def canonical_call(self, name: str, args: dict | None = None) -> dict:
        """三面共用的 canonical call 记录（与动作面无关）。"""
        tool = self._tools.get(name)
        if tool is None:
            raise UnknownToolError(name)
        return {
            "tool": name,
            "args": normalize_args(args),
            "schema_digest": self.schema_digest(name),
            "risk": tool.risk,
        }

    def render_surface(self, name: str, surface: str,
                       args: dict | None = None) -> dict:
        """把同一工具的 canonical call 渲染到 units / tools / code 三个动作面。

        canonical 字段三面完全一致；surface_call 才是各面特有的可执行形态。
        不支持的面抛 UnsupportedSurfaceError，不返回降级结果。
        """
        if surface not in SURFACES:
            raise UnsupportedSurfaceError(surface)
        tool = self._tools.get(name)
        if tool is None:
            raise UnknownToolError(name)
        canonical = self.canonical_call(name, args)
        if surface == "units":
            call = {"surface": "units", "unit": name, "args": canonical["args"]}
        elif surface == "tools":
            call = {"surface": "tools", "tool": name, "arguments": canonical["args"]}
        else:
            call = {"surface": "code",
                    "python": f"_tool({name!r}, **{json.dumps(canonical['args'], ensure_ascii=False)})"}
        return {"tool": name, "surface": surface, "supported": True,
                "canonical": canonical, "surface_call": call}

    def surface_equivalence_report(self, args: dict | None = None) -> dict:
        """对全部工具做三面 canonical 等价断言。"""
        mismatches, tools = [], []
        for tool in self._tools.values():
            rendered, digests = {}, []
            for surface in SURFACES:
                r = self.render_surface(tool.name, surface, args)
                rendered[surface] = r
                digests.append(json.dumps(r["canonical"], ensure_ascii=False, sort_keys=True))
            ok = len(set(digests)) == 1
            tools.append({"tool": tool.name, "ok": ok,
                          "schema_digest": self.schema_digest(tool.name)})
            if not ok:
                mismatches.append(tool.name)
        return {"ok": not mismatches, "surfaces": list(SURFACES),
                "total": len(tools), "mismatches": mismatches, "tools": tools}

    def export_surface_manifest(self) -> str:
        """导出三动作面 manifest（JSON）：一份定义，三种调用形态。"""
        payload = {"version": "1.0", "surfaces": list(SURFACES), "tools": []}
        for tool in self._tools.values():
            surfaces = {s: self.render_surface(tool.name, s)["surface_call"]
                        for s in SURFACES}
            payload["tools"].append({
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
                "risk": tool.risk,
                "schema_digest": self.schema_digest(tool.name),
                "surfaces": surfaces,
            })
        return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)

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
    """懒加载并返回默认工具注册表。"""
    global _default_registry
    if _default_registry is None:
        _default_registry = _build_default_registry()
    return _default_registry
