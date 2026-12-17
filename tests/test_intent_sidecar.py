"""只读意图侧车：分类记录 + fail-open 降级；不改动主循环消息与派发决策。"""

from __future__ import annotations

import json

from liquid_loop.freehand_local import LocalSession
from liquid_loop.intent import sidecar


def test_observe_turn_exemplar_like_phrase_records_label():
    record = sidecar.observe_turn("继续")
    assert record["abstain"] is False
    assert record["label"] == "continue"
    assert record["top_score"] > 0.0
    assert isinstance(record["margin"], float)


def test_observe_turn_zero_overlap_abstains():
    record = sidecar.observe_turn("龘麤灪爨")
    assert record["abstain"] is True
    assert record["top_score"] == 0.0


def test_observe_turn_empty_input_abstains_without_error():
    record = sidecar.observe_turn("")
    assert record["abstain"] is True
    assert "sidecar_error" not in record


def test_observe_turn_exception_is_fail_open(monkeypatch):
    def boom(text, matcher=None):
        raise RuntimeError("intent down")

    monkeypatch.setattr(sidecar.userintent, "classify_detail", boom)
    record = sidecar.observe_turn("继续")
    assert record["sidecar_error"] == "RuntimeError"


class _FinishingClient:
    """单轮收尾的假客户端；记录收到的 messages 供断言。"""

    def __init__(self) -> None:
        self.seen: list[list[dict]] = []

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        self.seen.append(json.loads(json.dumps(messages)))
        return {"content": "done", "tool_calls": [], "input_tokens": 10,
                "cached_tokens": 0, "output_tokens": 10, "context_tokens": 10,
                "cost_usd": None}


def test_session_records_sidecar_without_altering_transcript(tmp_path):
    session = LocalSession(tmp_path / "s", workdir=str(tmp_path))
    client = _FinishingClient()
    session.run("继续把调研结果汇总", client)

    assert session.intent_sidecar is not None
    assert "label" in session.intent_sidecar
    assert "abstain" in session.intent_sidecar

    messages = json.loads(session.transcript_path.read_text(encoding="utf-8"))
    user_msgs = [m for m in messages if m.get("role") == "user"]
    assert user_msgs[0]["content"] == "继续把调研结果汇总"

    journal = [json.loads(line) for line in session.log_path.read_text(encoding="utf-8").splitlines()]
    assert any(record["kind"] == "intent_sidecar" for record in journal)
