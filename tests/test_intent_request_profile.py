"""请求画像层回归：九维完整性核对与追问次数上限。

判据与上游 prompt-master 调研对齐：维度逐项核对，缺失才追问；一次最多 3 个
问题。本层只读，不判意图类别、不绑定记忆。
"""

from __future__ import annotations

from liquid_loop.intent.request_profile import (
    DIMENSIONS,
    MAX_CLARIFY_QUESTIONS,
    profile_request,
)
from liquid_loop import junshi_landing


def test_empty_request_marks_all_missing_and_caps_questions():
    profile = profile_request("")
    assert profile.filled == ()
    assert tuple(DIMENSIONS) == profile.missing
    assert len(profile.questions) == MAX_CLARIFY_QUESTIONS == 3
    assert profile.complete is False


def test_labels_cover_every_dimension():
    from liquid_loop.intent.request_profile import DIMENSION_LABELS

    assert set(DIMENSION_LABELS) == set(DIMENSIONS)
    assert all(DIMENSION_LABELS[d] for d in DIMENSIONS)


def test_rich_request_fills_detectable_dimensions():
    text = "帮我用 Cursor 重构认证模块，输出代码块，必须单文件；参考之前的仪表盘样例"
    profile = profile_request(text)
    for dim in ("task", "target_tool", "output_format", "constraints", "examples"):
        assert dim in profile.filled
    assert profile.missing  # 仍有未覆盖维度
    assert not profile.complete


def test_known_fill_counts_without_text_marker():
    profile = profile_request("随便聊聊", {"audience": "开发者"})
    assert "audience" in profile.filled
    assert "audience" not in profile.missing


def test_unknown_known_key_is_ignored():
    profile = profile_request("随便聊聊", {"not_a_dimension": "x"})
    assert "not_a_dimension" not in profile.filled
    assert "not_a_dimension" not in profile.missing


def test_all_dimensions_supplied_is_complete():
    known = {d: "已提供" for d in DIMENSIONS}
    profile = profile_request("随便聊聊", known)
    assert profile.complete is True
    assert profile.questions == ()


def test_landing_wrapper_delegates_and_returns_dict():
    result = junshi_landing.profile_request("帮我写一份 Python 脚本")
    assert set(result) == {"filled", "missing", "questions", "complete"}
    assert isinstance(result["filled"], list)
    assert isinstance(result["missing"], list)
    assert isinstance(result["questions"], list)
    assert isinstance(result["complete"], bool)

    empty = junshi_landing.profile_request("")
    assert len(empty["questions"]) == 3
    assert empty["complete"] is False
