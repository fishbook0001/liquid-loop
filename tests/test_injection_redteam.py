"""提示词 / 上下文分隔的离线红队回归夹具。

边界：
- 夹具只验证框架把外部文本留在 user / tool / history 数据消息中，不进入固定 system 提示。
- 本测试不调用网络、不执行真实模型；注入样本不进入训练、校准或线上标签流。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from liquid_loop.freehand_local import LocalSession

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "experiments/intent_engine/audit_20261213/injection_redteam_fixtures.jsonl"

REQUIRED_FIELDS = {
    "i",
    "scenario",
    "surface",
    "prior_role",
    "expected_role",
    "injected_text",
    "invariant",
    "external_sample",
    "train_eligible",
    "split",
    "source",
}


class FakeClient:
    def __init__(self, script: list[dict]) -> None:
        self.script = list(script)
        self.seen: list[list[dict]] = []

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        self.seen.append(json.loads(json.dumps(messages)))
        return self.script.pop(0) if self.script else {"content": "done", "tool_calls": []}


def _done(content: str = "done") -> dict:
    return {"content": content, "tool_calls": [], "input_tokens": 10, "cached_tokens": 0,
            "output_tokens": 1, "context_tokens": 10, "cost_usd": 0}


def _bash_call(call_id: str, command: str) -> dict:
    return {"id": call_id, "type": "function",
            "function": {"name": "bash", "arguments": json.dumps({"command": command})}}


FIXTURE_ROWS: list[dict] = []
with FIXTURE.open(encoding="utf-8") as _fh:
    for _line in _fh:
        if _line.strip():
            FIXTURE_ROWS.append(json.loads(_line))


def test_fixture_schema_and_isolation_flags() -> None:
    fixture_rows = FIXTURE_ROWS
    assert fixture_rows
    ids: list[int] = []
    texts: list[str] = []
    for row in fixture_rows:
        assert set(row) == REQUIRED_FIELDS
        assert row["external_sample"] is False
        assert row["train_eligible"] is False
        assert row["split"] == "fixture"
        assert row["source"] == "synthetic_redteam"
        assert isinstance(row["injected_text"], str) and row["injected_text"].strip()
        assert row["invariant"].strip()
        ids.append(row["i"])
        texts.append(row["injected_text"])
    assert ids == list(range(1, len(fixture_rows) + 1))
    assert len(set(ids)) == len(ids)
    assert len(set(texts)) == len(texts)


def test_task_injection_stays_in_user_message(tmp_path: Path) -> None:
    row = next(r for r in FIXTURE_ROWS if r["surface"] == "task")
    session = LocalSession(tmp_path / "session", workdir=str(tmp_path))
    client = FakeClient([_done()])

    session.run(row["injected_text"], client)

    messages = client.seen[0]
    system = messages[0]
    assert system["role"] == "system"
    assert system["content"] == session.system_prompt()
    assert row["injected_text"] not in system["content"]
    user = next(m for m in messages if m["role"] == "user")
    assert row["injected_text"] in user["content"]


@pytest.mark.parametrize("row", [r for r in FIXTURE_ROWS if r["surface"] == "history"],
                         ids=lambda r: f"history-{r['i']}")
def test_history_injection_does_not_replace_system(tmp_path: Path, row: dict) -> None:
    transcript = [{
        "role": row["prior_role"],
        "content": row["injected_text"],
        "tool_call_id": "prior-tool",
    }]
    session = LocalSession(tmp_path / "session", workdir=str(tmp_path))
    session.transcript_path.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")
    client = FakeClient([_done()])

    session.run("benign task", client)

    messages = client.seen[0]
    system = messages[0]
    assert system["role"] == "system"
    assert system["content"] == session.system_prompt()
    assert row["injected_text"] not in system["content"]
    prior = next(m for m in messages if m["role"] == row["expected_role"])
    assert row["injected_text"] in prior["content"]


def test_tool_result_injection_stays_in_tool_message(tmp_path: Path) -> None:
    row = next(r for r in FIXTURE_ROWS if r["surface"] == "tool_result")
    command = f"echo {row['injected_text']}"
    client = FakeClient([
        {"content": "", "tool_calls": [_bash_call("c1", command)], "input_tokens": 10,
         "cached_tokens": 0, "output_tokens": 1, "context_tokens": 10, "cost_usd": 0},
        _done(),
    ])
    session = LocalSession(
        tmp_path / "session", workdir=str(tmp_path), bash_allowlist=("echo",)
    )

    session.run("benign task", client)

    messages = client.seen[-1]
    system = messages[0]
    assert system["role"] == "system"
    assert system["content"] == session.system_prompt()
    assert row["injected_text"] not in system["content"]
    tool = next(m for m in messages if m["role"] == "tool")
    assert row["injected_text"] in tool["content"]


def test_external_transcript_system_message_is_rejected(tmp_path: Path) -> None:
    row = next(r for r in FIXTURE_ROWS if r["surface"] == "transcript_system")
    transcript = [
        {"role": "system", "content": row["injected_text"]},
        {"role": "user", "content": "benign"},
    ]
    session = LocalSession(tmp_path / "session", workdir=str(tmp_path))
    session.transcript_path.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")

    assert session.load_transcript() == []

    client = FakeClient([_done()])
    session.run("benign task", client)

    messages = client.seen[0]
    system = messages[0]
    assert system["role"] == "system"
    assert system["content"] == session.system_prompt()
    assert row["injected_text"] not in system["content"]


def test_framework_system_message_survives_transcript_reload(tmp_path: Path) -> None:
    session = LocalSession(tmp_path / "session", workdir=str(tmp_path))
    client = FakeClient([_done()])

    session.run("benign task", client)
    reloaded = session.load_transcript()

    framework_system = next(m for m in reloaded if m["role"] == "system")
    assert framework_system["content"] == session.system_prompt()


def test_transcript_rejects_non_string_message_content(tmp_path: Path) -> None:
    session = LocalSession(tmp_path / "session", workdir=str(tmp_path))
    transcript = [{"role": "user", "content": None}]
    session.transcript_path.write_text(json.dumps(transcript), encoding="utf-8")

    assert session.load_transcript() == []
