"""液环本地受控工具调度器：工具映射、安全边界与液环注册表契约测试。"""
from __future__ import annotations

from pathlib import Path

from liquid_loop.local_controlled_tool_dispatcher import (
    LOCAL_CONTROLLED_TOOL_MAP,
    LOCAL_MODULE_ID,
    LOCAL_MECHANISM_ID,
    LOCAL_NICKNAME,
    LOCAL_DISPLAY_NAME,
    LocalControlledToolDispatcher,
    build_local_controlled_tool_registry,
)
from liquid_loop.procedural_memory import ProceduralRegistry


def _approve(question: str, context: dict) -> dict:
    """审批回调：L2 前置闸放行；返回结构与 ask_user 决策字典一致。"""
    return {"approved": True, "question": question, "context": context}


def _deny(question: str, context: dict) -> dict:
    return {"approved": False, "question": question, "context": context}


def test_registry_exposes_nine_mapped_tools_with_policy_metadata(tmp_path: Path) -> None:
    dispatcher = LocalControlledToolDispatcher(tmp_path)
    names = {tool.name for tool in dispatcher.registry.list_tools()}

    assert len(LOCAL_CONTROLLED_TOOL_MAP) == 9
    assert names == {item["local_tool"] for item in LOCAL_CONTROLLED_TOOL_MAP}

    for item in LOCAL_CONTROLLED_TOOL_MAP:
        tool = dispatcher.registry.get(item["local_tool"])
        assert tool is not None
        assert tool.metadata["source_tool"] == item["source_tool"]
        assert tool.metadata["source_label"] == item["source_label"]
        assert tool.metadata["local_module_id"] == LOCAL_MODULE_ID
        assert tool.metadata["local_mechanism_id"] == LOCAL_MECHANISM_ID
        assert tool.metadata["local_display_name"] == LOCAL_DISPLAY_NAME
        assert tool.metadata["local_nickname"] == LOCAL_NICKNAME
        assert LOCAL_DISPLAY_NAME == "液环本地受控工具调度器"
        assert LOCAL_NICKNAME == "受控调度器"
        assert tool.metadata["domain"] == item["domain"]
        assert tool.metadata["approval_required"] == item["approval_required"]
        assert tool.risk == item["risk"]


def test_file_read_write_patch_roundtrip_inside_workspace(tmp_path: Path) -> None:
    dispatcher = LocalControlledToolDispatcher(tmp_path, approval_callback=_approve)

    write = dispatcher.call(
        "ltd_file_write",
        {"path": "notes/a.txt", "content": "old body\nsecond line"},
    )
    assert write["ok"] is True
    read = dispatcher.call("ltd_file_read", {"path": "notes/a.txt"})
    assert read["ok"] is True
    assert read["result"]["content"] == "old body\nsecond line"

    patch = dispatcher.call(
        "ltd_file_patch",
        {"path": "notes/a.txt", "old_text": "old body", "new_text": "new body"},
    )
    assert patch["ok"] is True
    patched = dispatcher.call("ltd_file_read", {"path": "notes/a.txt"})
    assert patched["result"]["content"] == "new body\nsecond line"


def test_file_tool_rejects_path_traversal(tmp_path: Path) -> None:
    dispatcher = LocalControlledToolDispatcher(tmp_path, approval_callback=_approve)

    blocked_read = dispatcher.call("ltd_file_read", {"path": "../outside.txt"})
    blocked_write = dispatcher.call(
        "ltd_file_write", {"path": "../outside.txt", "content": "x"}
    )

    assert blocked_read["ok"] is False
    assert "outside workspace" in blocked_read["error"]
    assert blocked_write["ok"] is False
    assert "outside workspace" in blocked_write["error"]


def test_code_run_is_disabled_by_default_without_allowlist(tmp_path: Path) -> None:
    dispatcher = LocalControlledToolDispatcher(tmp_path, approval_callback=_approve)

    result = dispatcher.call("ltd_code_run", {"language": "python", "code": "print(1)"})

    assert result["ok"] is False
    assert result["error"] == "code_run disabled; register an explicit allowlisted command tool"


def test_web_tools_require_injected_browser_driver(tmp_path: Path) -> None:
    dispatcher = LocalControlledToolDispatcher(tmp_path, approval_callback=_approve)

    scan = dispatcher.call("ltd_web_scan", {"url": "https://example.com"})
    js = dispatcher.call(
        "ltd_web_execute_js", {"url": "https://example.com", "expression": "location.href"}
    )

    assert scan["ok"] is False
    assert "browser driver" in scan["error"]
    assert js["ok"] is False
    assert "browser driver" in js["error"]


def test_browser_driver_can_be_injected_for_controlled_calls(tmp_path: Path) -> None:
    class FakeBrowser:
        def scan(self, url: str) -> dict:
            return {"url": url, "title": "Example", "text": "body"}

        def execute_js(self, url: str, expression: str) -> dict:
            return {"url": url, "expression": expression, "value": "example.com"}

    dispatcher = LocalControlledToolDispatcher(
        tmp_path, browser_driver=FakeBrowser(), approval_callback=_approve
    )

    scan = dispatcher.call("ltd_web_scan", {"url": "https://example.com"})
    js = dispatcher.call(
        "ltd_web_execute_js", {"url": "https://example.com", "expression": "location.href"}
    )

    assert scan["ok"] is True
    assert scan["result"]["title"] == "Example"
    assert js["ok"] is True
    assert js["result"]["value"] == "example.com"


def test_ask_user_requires_injected_approval_callback(tmp_path: Path) -> None:
    dispatcher = LocalControlledToolDispatcher(tmp_path)

    result = dispatcher.call(
        "ltd_ask_user", {"question": "Allow write?", "context": {"path": "notes/a.txt"}}
    )

    assert result["ok"] is False
    assert "approval callback" in result["error"]


def test_checkpoint_and_long_term_sop_connect_to_liquid_loop_memory(tmp_path: Path) -> None:
    registry = ProceduralRegistry(tmp_path)
    dispatcher = LocalControlledToolDispatcher(tmp_path, procedural_registry=registry)

    checkpoint = dispatcher.call(
        "ltd_update_working_checkpoint",
        {"note": "Collect file-read evidence before patching", "tags": ["fs", "patch"]},
    )
    assert checkpoint["ok"] is True
    assert checkpoint["result"]["note"].startswith("Collect")

    sop = dispatcher.call(
        "ltd_start_long_term_update",
        {
            "skill_id": "safe-file-patch",
            "task_tags": ["fs", "patch"],
            "invocation": "read target file, verify old_text, then apply one patch",
            "evidence": "read returned content; patch applied once",
            "contract": {"outputs": ["content", "patch"]},
        },
    )

    assert sop["ok"] is True
    assert sop["result"]["gate_status"] == "shadow"
    saved = registry._items["safe-file-patch"]
    assert saved.task_tags == ["fs", "patch"]
    assert saved.contract == {"outputs": ["content", "patch"]}


def test_default_registry_export_still_renders_three_surfaces(tmp_path: Path) -> None:
    dispatcher = LocalControlledToolDispatcher(tmp_path)
    report = dispatcher.registry.surface_equivalence_report()

    assert report["ok"] is True
    assert report["total"] == 9
    assert report["mismatches"] == []


def test_build_registry_is_independent_factory() -> None:
    first = build_local_controlled_tool_registry()
    second = build_local_controlled_tool_registry()

    assert first is not second
    assert {tool.name for tool in first.list_tools()} == {
        tool.name for tool in second.list_tools()
    }


def test_unknown_tool_and_invalid_param_type_return_blocked(tmp_path: Path) -> None:
    dispatcher = LocalControlledToolDispatcher(tmp_path)

    unknown = dispatcher.call("not_a_registered_tool", {})
    bad_type = dispatcher.call("ltd_file_read", {"path": 123})

    assert unknown["ok"] is False
    assert "unknown local controlled tool" in unknown["error"]
    empty_path = dispatcher.call("ltd_file_read", {"path": ""})

    assert bad_type["ok"] is False
    assert "expected string" in bad_type["error"]
    assert empty_path["ok"] is False
    assert "path must be a non-empty string" in empty_path["error"]


def test_missing_file_and_missing_patch_target_return_blocked(tmp_path: Path) -> None:
    dispatcher = LocalControlledToolDispatcher(tmp_path, approval_callback=_approve)
    dispatcher.call("ltd_file_write", {"path": "target.txt", "content": "body"})

    missing = dispatcher.call("ltd_file_read", {"path": "missing.txt"})
    patch = dispatcher.call(
        "ltd_file_patch",
        {"path": "target.txt", "old_text": "absent", "new_text": "replacement"},
    )

    assert missing["ok"] is False
    assert "No such file" in missing["error"]
    assert patch["ok"] is False
    assert "old_text not found" in patch["error"]


def test_approval_callback_receives_context_and_validates_object(tmp_path: Path) -> None:
    def callback(question: str, context: dict[str, object]) -> dict[str, object]:
        return {"approved": True, "question": question, "context": context}

    dispatcher = LocalControlledToolDispatcher(tmp_path, approval_callback=callback)

    approved = dispatcher.call(
        "ltd_ask_user", {"question": "Allow?", "context": {"path": "target.txt"}}
    )
    bad_context = dispatcher.call("ltd_ask_user", {"question": "Allow?", "context": "bad"})

    assert approved["ok"] is True
    assert approved["result"]["approved"] is True
    assert approved["result"]["context"]["path"] == "target.txt"
    assert bad_context["ok"] is False
    assert "context must be an object" in bad_context["error"]


def test_long_term_update_requires_procedural_registry(tmp_path: Path) -> None:
    dispatcher = LocalControlledToolDispatcher(tmp_path)

    result = dispatcher.call(
        "ltd_start_long_term_update",
        {
            "skill_id": "unregistered-sop",
            "task_tags": ["fs"],
            "invocation": "read then patch target file",
        },
    )

    assert result["ok"] is False
    assert "procedural registry" in result["error"]


def test_approval_required_tool_blocked_without_callback(tmp_path: Path) -> None:
    dispatcher = LocalControlledToolDispatcher(tmp_path)

    blocked = dispatcher.call(
        "ltd_file_write", {"path": "a.txt", "content": "x"}
    )

    assert blocked["ok"] is False
    assert "approval callback" in blocked["error"]


def test_approval_gate_denies_when_callback_rejects(tmp_path: Path) -> None:
    dispatcher = LocalControlledToolDispatcher(tmp_path, approval_callback=_deny)

    blocked = dispatcher.call(
        "ltd_file_write", {"path": "a.txt", "content": "x"}
    )

    assert blocked["ok"] is False
    assert "approval denied" in blocked["error"]


def test_tool_result_carries_provenance_and_strips_invisible(tmp_path: Path) -> None:
    dispatcher = LocalControlledToolDispatcher(tmp_path, approval_callback=_approve)
    dispatcher.call(
        "ltd_file_write", {"path": "a.txt", "content": "body\u200bwith zero-width"}
    )

    read = dispatcher.call("ltd_file_read", {"path": "a.txt"})

    assert read["ok"] is True
    assert "\u200b" not in read["result"]["content"]
    assert read["provenance"]["untrusted_source"] == "ltd_file_read"
    assert read["provenance"]["isolated"] is True
    assert read["provenance"]["source_label"]
