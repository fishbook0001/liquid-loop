"""意图标签边界规则回归测试（配套 ``docs/intent_audit/label_boundary_rules.md``）。

边界：
- 只测规则文档中可由字面 / 上下文集合确定性复算的子集；语义交叉裁定见文档 §7.2，
  不在这里伪造分类器输出。
- 不修改 ``intent_labels.jsonl``、原型池、``intent_plan.py`` 策略表或分发行为。
- 本地规则函数是文档口径的测试镜像；生产分类与规划行为由 ``test_intent_plan.py``
  及其意图包测试覆盖。
"""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

from liquid_loop.intent.userintent import EXEMPLARS, UserIntent
from liquid_loop_orchestrator.intent_plan import (
    _CONFIRM_PHRASES,
    _CONTINUE_PHRASES,
    _EXPAND_PHRASES,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
LEDGER = REPO_ROOT / "experiments/intent_engine/audit_20261212/ledger.tsv"

# R4-D1：投料模板标记。与文档 §4.1 一致；只做字面命中，不做语义投料判断。
SOURCE_MARKERS = (
    "复制打开",
    "v.douyin.com",
    "抖音",
    "https://",
    "军师调研",
    "链接",
)


def _has_source_marker(text: str) -> bool:
    return any(marker in text for marker in SOURCE_MARKERS)


def _r3_disposition(text: str, pending: bool) -> str:
    """R3 确定性子集：上下文短语优先；无上下文裸动作词归 execute；投料标记归 source。

    语义型 continue（如「重启 tabbit 然后继续」）与多意图主句判定不在此函数内复算。
    """
    raw = text.strip()
    if pending:
        if raw in _CONTINUE_PHRASES:
            return "continue"
        if raw in _CONFIRM_PHRASES:
            return "confirm"
        if raw in _EXPAND_PHRASES:
            return "expand"
    if _has_source_marker(raw):
        return "source"
    return "execute"


# 文档 §6 裁定索引：i -> (采纳标签, 裁定类型, 规则编号)
# boundary 行保留双候选，不回写台账或原始标注。
ADJUDICATION: dict[int, tuple[str, str, str]] = {
    4: ("query", "maintain", "R1-Q"),
    7: ("discuss", "maintain", "R1-D3"),
    12: ("execute", "change", "R3-D2"),
    21: ("meta|correct", "maintain", "R1-D4"),
    36: ("expand", "maintain", "R2-D2"),
    40: ("correct", "change", "R1-D1"),
    50: ("discuss", "maintain", "R1-D3"),
    57: ("expand", "maintain", "R4.2"),
    62: ("execute", "change", "R4-D3"),
    65: ("discuss", "maintain", "R1-Q"),
    68: ("execute", "maintain", "R3-D2"),
    76: ("continue", "change", "R3-C"),
    89: ("correct", "change", "R1-D1"),
    97: ("continue", "maintain", "R3-D3"),
    98: ("source", "change", "R4-D1"),
    113: ("execute", "maintain", "R3-D2"),
}


def _load_ledger() -> dict[int, dict[str, str]]:
    if not LEDGER.exists():
        pytest.skip(f"audit ledger missing: {LEDGER}")
    rows: dict[int, dict[str, str]] = {}
    with LEDGER.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            rows[int(row["i"])] = row
    return rows


# ── R3：continue / execute 上下文约束 ──────────────────────────────────────


@pytest.mark.parametrize(
    "text,pending,expected",
    [
        ("蒸馏", False, "execute"),
        ("更新", False, "execute"),
        ("调研一下", False, "execute"),
        ("继续", True, "continue"),
        ("好", True, "confirm"),
        ("补充", True, "expand"),
    ],
)
def test_r3_phrase_and_bare_verb(text: str, pending: bool, expected: str) -> None:
    assert _r3_disposition(text, pending) == expected


def test_phrase_sets_are_disjoint() -> None:
    """承接 / 认可 / 追加短语不得互相覆盖，避免规划层上下文绑定串标签。"""
    assert not (_CONTINUE_PHRASES & _CONFIRM_PHRASES)
    assert not (_CONTINUE_PHRASES & _EXPAND_PHRASES)
    assert not (_CONFIRM_PHRASES & _EXPAND_PHRASES)


@pytest.mark.parametrize(
    "phrase,expected_set",
    [
        ("继续", _CONTINUE_PHRASES),
        ("接着来", _CONTINUE_PHRASES),
        ("好", _CONFIRM_PHRASES),
        ("补充", _EXPAND_PHRASES),
    ],
)
def test_document_phrase_membership(phrase: str, expected_set: frozenset[str]) -> None:
    assert phrase in expected_set


# ── R4-D1：投料标记字面识别 ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text,has_marker",
    [
        ("0.02 复制打开抖音，看看【Agent创世纪的作品】", True),
        (
            "接受你的全量建议同时并行4.15 复制打开抖音，看看【AI摸鱼局的作品】 "
            "https://v.douyin.com/8UNHLjmc0G4/ 军师调研",
            True,
        ),
        ("补投", False),
        ("蒸馏", False),
    ],
)
def test_source_marker_detection(text: str, has_marker: bool) -> None:
    assert _has_source_marker(text) is has_marker


def test_ledger_i98_carries_source_marker() -> None:
    rows = _load_ledger()
    row = rows[98]
    assert row["orig"] == "source"
    assert _has_source_marker(row["text"])


# ── §6：16 条裁定索引与 REPORT 汇总口径对账 ──────────────────────────────


def test_adjudication_set_matches_report_summary() -> None:
    changed = {i for i, (_, kind, _) in ADJUDICATION.items() if kind == "change"}
    maintained = {i for i, (_, kind, _) in ADJUDICATION.items() if kind == "maintain"}
    # 边界例仍计入维持口径；此处只记录需要低置信澄清的索引。
    boundary = {21, 57}

    assert changed == {12, 40, 62, 76, 89, 98}
    assert maintained == {4, 7, 21, 36, 50, 57, 65, 68, 97, 113}
    assert boundary <= maintained
    assert len(ADJUDICATION) == 16
    assert changed | maintained == set(ADJUDICATION)


@pytest.mark.parametrize("index,record", list(ADJUDICATION.items()))
def test_adjudication_label_is_ledger_consistent(
    index: int, record: tuple[str, str, str]
) -> None:
    adopted, _kind, _rule = record
    row = _load_ledger()[index]
    candidates = adopted.split("|")
    assert row["mine"] in candidates or row["orig"] in candidates
    # 改判行采纳标签必须等于原始台账标签；维持行采纳标签必须等于独立标注。
    # 双候选边界例（含竖线）只校验两个候选都出现在台账两侧。
    if "|" in adopted:
        assert row["mine"] in candidates and row["orig"] in candidates
    elif _kind == "change":
        assert adopted == row["orig"]
    elif _kind == "maintain":
        assert adopted == row["mine"]


def test_ledger_has_exactly_sixteen_disagreements() -> None:
    rows = _load_ledger()
    disagreements = [row for row in rows.values() if row["agree"] == "N"]
    assert len(disagreements) == 16
    assert {int(row["i"]) for row in disagreements} == set(ADJUDICATION)


# ── 原型池完整性（只读校验，不改动 exemplar）──────────────────────────────


@pytest.mark.parametrize("intent", list(UserIntent))
def test_exemplars_within_intent_are_unique(intent: UserIntent) -> None:
    exemplars = EXEMPLARS[intent]
    assert len(exemplars) == len(set(exemplars))


def test_exemplar_strings_do_not_duplicate_across_labels() -> None:
    seen: dict[str, UserIntent] = {}
    for intent, exemplars in EXEMPLARS.items():
        for text in exemplars:
            assert text not in seen, f"{text!r} duplicated: {seen[text]}, {intent}"
            seen[text] = intent
