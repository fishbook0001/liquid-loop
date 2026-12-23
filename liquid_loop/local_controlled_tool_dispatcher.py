"""本地受控工具调度器：按工作区边界调度工具入口。

## 输入 / 输出槽位
- 本地机制 id：``controlled-tool-dispatcher``；工具定义进入现有 ``ToolRegistry``，可执行入口由本调度器调度。

## 现行判定条件
- 调度边界为工作区；GenericAgent 仅作外部工具语义参考。

## 历史与边界依据
- 轻量化改写；不继承原始 GenericAgent 的前端、ADB、运行时装包、动态工具自写入或持久浏览器登录态。
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

from .procedural_memory import ProceduralRegistry
from .result_isolation import isolate_result
from .tool_self_report import ToolDef, ToolRegistry, normalize_args

LOCAL_MODULE_ID = "ll-local-controlled-tool-dispatcher"
LOCAL_MECHANISM_ID = "controlled-tool-dispatcher"
LOCAL_DISPLAY_NAME = "液环本地受控工具调度器"
LOCAL_NICKNAME = "受控调度器"
UPSTREAM_SOURCE: dict[str, object] = {
    "label": "GenericAgent",
    "source_kind": "atomic tool semantics reference; upstream runtime, frontend, device control and browser login state were not vendored",
    "adaptation_scope": [
        "原子工具定义与工具注册表映射",
        "工作区内文件读写与单次文本替换边界",
        "注入式浏览器调度",
        "注入式人工审批回调",
        "短期 checkpoint 与程序性 SOP 准入",
    ],
    "excluded_upstream_capabilities": [
        "完整前端",
        "ADB / 设备控制",
        "运行时装包",
        "动态工具自写入",
        "持久浏览器登录态",
        "真实浏览器或网络驱动内置",
    ],
}


class BrowserDriver(Protocol):
    """受控浏览器驱动接口；具体浏览器实现由上层注入。"""

    def scan(self, url: str) -> dict[str, Any]:
        """读取网页可读内容。"""

    def execute_js(self, url: str, expression: str) -> dict[str, Any]:
        """在指定页面执行受控 JS 表达式。"""


ApprovalCallback = Callable[[str, dict[str, Any]], dict[str, Any]]


@dataclass(frozen=True)
class _ToolSpec:
    source_tool: str
    local_tool: str
    description: str
    domain: str
    risk: str
    approval_required: bool
    parameters: dict[str, dict[str, Any]]
    returns: str


_TOOL_SPECS: list[_ToolSpec] = [
    _ToolSpec(
        source_tool="code_run",
        local_tool="ltd_code_run",
        description="Restricted code/command entry. The local code-run tool is disabled by default.",
        domain="terminal",
        risk="high",
        approval_required=True,
        parameters={
            "language": {"type": "string", "required": True},
            "code": {"type": "string", "required": True},
        },
        returns="blocked diagnostic or allowlisted command result",
    ),
    _ToolSpec(
        source_tool="file_read",
        local_tool="ltd_file_read",
        description="Read a text file inside the dispatcher workspace root.",
        domain="filesystem",
        risk="low",
        approval_required=False,
        parameters={"path": {"type": "string", "required": True}},
        returns="content, relative path, and byte count",
    ),
    _ToolSpec(
        source_tool="file_write",
        local_tool="ltd_file_write",
        description="Create or overwrite a text file inside the dispatcher workspace root.",
        domain="filesystem",
        risk="medium",
        approval_required=True,
        parameters={
            "path": {"type": "string", "required": True},
            "content": {"type": "string", "required": True},
        },
        returns="relative path and byte count",
    ),
    _ToolSpec(
        source_tool="file_patch",
        local_tool="ltd_file_patch",
        description="Apply one verified string replacement to a workspace text file.",
        domain="filesystem",
        risk="medium",
        approval_required=True,
        parameters={
            "path": {"type": "string", "required": True},
            "old_text": {"type": "string", "required": True},
            "new_text": {"type": "string", "required": True},
            "replace_all": {"type": "boolean"},
        },
        returns="relative path and replacement count",
    ),
    _ToolSpec(
        source_tool="web_scan",
        local_tool="ltd_web_scan",
        description="Read content from an injected controlled browser session.",
        domain="browser",
        risk="medium",
        approval_required=False,
        parameters={"url": {"type": "string", "required": True}},
        returns="browser scan result dict",
    ),
    _ToolSpec(
        source_tool="web_execute_js",
        local_tool="ltd_web_execute_js",
        description="Run a JS expression through an injected controlled browser driver.",
        domain="browser",
        risk="medium",
        approval_required=True,
        parameters={
            "url": {"type": "string", "required": True},
            "expression": {"type": "string", "required": True},
        },
        returns="browser JS result dict",
    ),
    _ToolSpec(
        source_tool="ask_user",
        local_tool="ltd_ask_user",
        description="Request human approval through an injected approval callback.",
        domain="human_approval",
        risk="medium",
        approval_required=True,
        parameters={
            "question": {"type": "string", "required": True},
            "context": {"type": "object"},
        },
        returns="approval decision dict",
    ),
    _ToolSpec(
        source_tool="update_working_checkpoint",
        local_tool="ltd_update_working_checkpoint",
        description="Store a short-term working checkpoint for the current task.",
        domain="memory",
        risk="low",
        approval_required=False,
        parameters={
            "note": {"type": "string", "required": True},
            "tags": {"type": "array"},
        },
        returns="checkpoint id, note, tags, and timestamp",
    ),
    _ToolSpec(
        source_tool="start_long_term_update",
        local_tool="ltd_start_long_term_update",
        description="Admit a procedural SOP into the Liquid Loop procedural memory registry.",
        domain="memory",
        risk="low",
        approval_required=False,
        parameters={
            "skill_id": {"type": "string", "required": True},
            "task_tags": {"type": "array", "required": True},
            "invocation": {"type": "string", "required": True},
            "evidence": {"type": "string"},
            "contract": {"type": "object"},
            "irreversible": {"type": "boolean"},
        },
        returns="procedural registry admission report",
    ),
]

LOCAL_CONTROLLED_TOOL_MAP: list[dict[str, Any]] = [
    {
        "source_tool": spec.source_tool,
        "local_tool": spec.local_tool,
        "domain": spec.domain,
        "risk": spec.risk,
        "approval_required": spec.approval_required,
        "source_label": UPSTREAM_SOURCE["label"],
        "local_module_id": LOCAL_MODULE_ID,
        "local_mechanism_id": LOCAL_MECHANISM_ID,
    }
    for spec in _TOOL_SPECS
]


def build_local_controlled_tool_registry() -> ToolRegistry:
    """Build an independent ToolRegistry containing the nine local controlled tools."""
    registry = ToolRegistry()
    for spec in _TOOL_SPECS:
        registry.register(
            ToolDef(
                name=spec.local_tool,
                description=spec.description,
                parameters=spec.parameters,
                returns=spec.returns,
                risk=spec.risk,
                version="1.0.0",
                metadata={
                    "source_tool": spec.source_tool,
                    "source_label": UPSTREAM_SOURCE["label"],
                    "local_module_id": LOCAL_MODULE_ID,
                    "local_mechanism_id": LOCAL_MECHANISM_ID,
                    "local_display_name": LOCAL_DISPLAY_NAME,
                    "local_nickname": LOCAL_NICKNAME,
                    "domain": spec.domain,
                    "approval_required": spec.approval_required,
                    "adaptation": "liquid-loop-local-controlled",
                },
            )
        )
    return registry


class LocalControlledToolDispatcher:
    """Dispatch locally controlled tools through Liquid Loop's registry and memory layer."""

    def __init__(
        self,
        workspace_root: str | Path,
        procedural_registry: ProceduralRegistry | None = None,
        browser_driver: BrowserDriver | None = None,
        approval_callback: ApprovalCallback | None = None,
    ) -> None:
        self.root = Path(workspace_root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.registry = build_local_controlled_tool_registry()
        self.procedural_registry = procedural_registry
        self.browser_driver = browser_driver
        self.approval_callback = approval_callback
        self._checkpoints: dict[str, dict[str, Any]] = {}

    def call(self, tool_name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        """Validate and dispatch one local controlled tool call."""
        normalized = normalize_args(args)
        tool = self.registry.get(tool_name)
        if tool is None:
            return self._blocked(tool_name, f"unknown local controlled tool: {tool_name}")

        param_errors = self.registry.validate_params(tool_name, normalized)
        if param_errors:
            return self._blocked(tool_name, "; ".join(param_errors))

        handler = getattr(self, f"_handle_{tool_name}", None)
        if handler is None:
            return self._blocked(tool_name, f"no handler registered for {tool_name}")

        # L2 前置审批闸：spec 标记 approval_required 的工具，执行前须有审批结论。
        # ask_user 的 handler 自身持有回调交互，不在此重复拦截。
        approval_required = bool(tool.metadata.get("approval_required"))
        if approval_required and tool_name != "ltd_ask_user":
            if self.approval_callback is None:
                return self._blocked(tool_name, "approval callback not injected")
            decision = self.approval_callback(
                tool_name, {"args": normalized, "risk": tool.risk}
            )
            if not (isinstance(decision, dict) and decision.get("approved") is True):
                return self._blocked(tool_name, "approval denied by injected gate")

        try:
            outcome: dict[str, Any] = handler(normalized)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            return self._blocked(tool_name, str(exc))

        if outcome.get("ok") is True:
            isolation = isolate_result(
                tool_name,
                outcome.get("result"),
                str(tool.metadata.get("source_label", "")),
            )
            outcome["result"] = isolation["result"]
            outcome["provenance"] = isolation["provenance"]
        return outcome

    def _resolve_path(self, raw_path: str) -> Path:
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ValueError("path must be a non-empty string")
        candidate = (self.root / raw_path).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise ValueError("path outside workspace")
        return candidate

    def _handle_ltd_code_run(self, args: dict[str, Any]) -> dict[str, Any]:
        return self._blocked(
            "ltd_code_run",
            "code_run disabled; register an explicit allowlisted command tool",
        )

    def _handle_ltd_file_read(self, args: dict[str, Any]) -> dict[str, Any]:
        path = self._resolve_path(args["path"])
        content = path.read_text(encoding="utf-8")
        return self._ok(
            "ltd_file_read",
            {
                "path": str(path.relative_to(self.root)),
                "content": content,
                "bytes": len(content.encode("utf-8")),
            },
        )

    def _handle_ltd_file_write(self, args: dict[str, Any]) -> dict[str, Any]:
        path = self._resolve_path(args["path"])
        content = str(args["content"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return self._ok(
            "ltd_file_write",
            {"path": str(path.relative_to(self.root)), "bytes": len(content.encode("utf-8"))},
        )

    def _handle_ltd_file_patch(self, args: dict[str, Any]) -> dict[str, Any]:
        path = self._resolve_path(args["path"])
        old_text = str(args["old_text"])
        new_text = str(args["new_text"])
        replace_all = bool(args.get("replace_all", False))
        current = path.read_text(encoding="utf-8")

        if old_text not in current:
            raise ValueError("old_text not found in target file")
        replacement_count = current.count(old_text) if replace_all else 1
        updated = current.replace(old_text, new_text) if replace_all else current.replace(
            old_text, new_text, 1
        )
        path.write_text(updated, encoding="utf-8")
        return self._ok(
            "ltd_file_patch",
            {
                "path": str(path.relative_to(self.root)),
                "replacements": replacement_count,
            },
        )

    def _handle_ltd_web_scan(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.browser_driver is None:
            return self._blocked("ltd_web_scan", "browser driver not injected")
        result = self.browser_driver.scan(str(args["url"]))
        return self._ok("ltd_web_scan", result)

    def _handle_ltd_web_execute_js(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.browser_driver is None:
            return self._blocked("ltd_web_execute_js", "browser driver not injected")
        result = self.browser_driver.execute_js(str(args["url"]), str(args["expression"]))
        return self._ok("ltd_web_execute_js", result)

    def _handle_ltd_ask_user(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.approval_callback is None:
            return self._blocked("ltd_ask_user", "approval callback not injected")
        context = args.get("context") or {}
        if not isinstance(context, dict):
            raise ValueError("context must be an object")
        decision = self.approval_callback(str(args["question"]), context)
        return self._ok("ltd_ask_user", decision)

    def _handle_ltd_update_working_checkpoint(self, args: dict[str, Any]) -> dict[str, Any]:
        checkpoint_id = f"cp-{len(self._checkpoints) + 1:04d}"
        checkpoint = {
            "checkpoint_id": checkpoint_id,
            "note": str(args["note"]),
            "tags": list(args.get("tags") or []),
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        self._checkpoints[checkpoint_id] = checkpoint
        return self._ok("ltd_update_working_checkpoint", checkpoint)

    def _handle_ltd_start_long_term_update(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.procedural_registry is None:
            return self._blocked(
                "ltd_start_long_term_update", "procedural registry not injected"
            )
        report = self.procedural_registry.admit(
            skill_id=str(args["skill_id"]),
            task_tags=list(args.get("task_tags") or []),
            invocation=str(args["invocation"]),
            evidence=str(args.get("evidence") or ""),
            contract=args.get("contract") or {},
            irreversible=bool(args.get("irreversible", False)),
        )
        return self._ok("ltd_start_long_term_update", report)

    @staticmethod
    def _ok(tool_name: str, result: Any) -> dict[str, Any]:
        return {"ok": True, "tool": tool_name, "result": result, "error": None}

    @staticmethod
    def _blocked(tool_name: str, error: str) -> dict[str, Any]:
        return {"ok": False, "tool": tool_name, "result": None, "error": error}


# Backward-compatible public aliases: canonical local names are
# LocalControlledToolDispatcher, LOCAL_CONTROLLED_TOOL_MAP, and
# build_local_controlled_tool_registry.
LocalGenericToolAdapter = LocalControlledToolDispatcher
GenericAgentAdapter = LocalControlledToolDispatcher
LOCAL_GENERIC_TOOL_MAP = LOCAL_CONTROLLED_TOOL_MAP
GENERIC_AGENT_TOOL_MAP = LOCAL_CONTROLLED_TOOL_MAP
build_local_generic_tool_registry = build_local_controlled_tool_registry
build_generic_agent_registry = build_local_controlled_tool_registry
