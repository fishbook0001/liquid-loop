"""复核离线回放未命中项。

分类口径：
- ``prototype_sparse``：预期标签可由句子动作指向支撑，现有原型 exemplar 过短或同构，长句语义漂移。
- ``context_missing``：continue 等标签依赖 pending；固定占位 pending 不能替代真实开放任务。
- ``boundary_adjacent``：预期标签与相邻标签共用对象或句式，需先复核规则边界。
- ``fixture_ambiguity``：夹具标注本身存在邻界歧义，需人工/规则复核后再决定是否保留标签。

本脚本只写复核台账与报告；不改原型、规则短语、策略表或派发逻辑。
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
REPLAY = REPO_ROOT / "experiments/intent_engine/audit_20261213/fixture_replay.jsonl"
REVIEW = REPO_ROOT / "experiments/intent_engine/audit_20261213/fixture_replay_review.jsonl"
REPORT = REPO_ROOT / "docs/intent_audit/synthetic_fixture_replay_review_20261213.md"

REVIEW_TABLE: dict[int, dict[str, str]] = {
    1: {"cause": "prototype_sparse", "disposition": "keep_expected", "rule_ref": "N/A", "evidence": "执行型审计动作；现有 execute exemplar 多为短指令，长步骤句被 correct 原型字面牵引。"},
    2: {"cause": "prototype_sparse", "disposition": "keep_expected", "rule_ref": "N/A", "evidence": "主句动词是整理清单，动作对象明确；流程性措辞导致向 meta 漂移。"},
    3: {"cause": "prototype_sparse", "disposition": "keep_expected", "rule_ref": "N/A", "evidence": "多步骤离线执行句；缺少同构 execute 原型样本。"},
    4: {"cause": "prototype_sparse", "disposition": "keep_expected", "rule_ref": "N/A", "evidence": "回归执行动作；correct 原型与“修正/保留样本”措辞相邻。"},
    5: {"cause": "context_missing", "disposition": "context_clarify", "rule_ref": "R3-D1", "evidence": "continue 依赖 pending 任务；占位 pending 不提供真实前序目标。"},
    7: {"cause": "context_missing", "disposition": "context_clarify", "rule_ref": "R3-D1", "evidence": "“接着”未命中固定 continue 短语集合，语义层不能把裸承接短语绑定到 pending。"},
    8: {"cause": "context_missing", "disposition": "context_clarify", "rule_ref": "R3-D1", "evidence": "“往下推进”需要开放任务背书；无真实 pending 时应澄清，不压单标签。"},
    10: {"cause": "prototype_sparse", "disposition": "keep_expected", "rule_ref": "N/A", "evidence": "长句确认带否定边界；confirm 原型以短认可词为主，易被 reset 撤回语义吸引。"},
    11: {"cause": "prototype_sparse", "disposition": "keep_expected", "rule_ref": "N/A", "evidence": "同意型长句；负向约束“不进训练集”放大了 reset 相似度。"},
    12: {"cause": "fixture_ambiguity", "disposition": "boundary_review", "rule_ref": "R1-D1 / R1-D2", "evidence": "“确认边界”可作 confirm，也可读作约束陈述；需先复核夹具标签，不宜直接改分类器。"},
    18: {"cause": "prototype_sparse", "disposition": "keep_expected", "rule_ref": "R2", "evidence": "显式“另外”追加动作；correct 原型覆盖了“案例/修正”相邻措辞。"},
    20: {"cause": "boundary_adjacent", "disposition": "boundary_review", "rule_ref": "R2 / R1-D2", "evidence": "expand 拓宽覆盖与 meta 流程治理相邻；先复核 R2 追加标记口径。"},
    22: {"cause": "prototype_sparse", "disposition": "keep_expected", "rule_ref": "R1-Q", "evidence": "事实询问“哪些标签”；query 原型偏短状态句，缺分类分布问法。"},
    23: {"cause": "boundary_adjacent", "disposition": "boundary_review", "rule_ref": "R1-Q / R2", "evidence": "询问能否进入训练路径是事实查询；expand 追加语义与 query 可用性询问相邻。"},
    24: {"cause": "boundary_adjacent", "disposition": "boundary_review", "rule_ref": "R1-Q", "evidence": "询问运行时状态是 query；生产链路措辞被 expand 原型吸引。"},
    25: {"cause": "boundary_adjacent", "disposition": "boundary_review", "rule_ref": "R1-D3 / R4", "evidence": "征求“能不能替代”的判断是 discuss；与 query 事实询问相邻。"},
    26: {"cause": "prototype_sparse", "disposition": "keep_expected", "rule_ref": "R1-D3", "evidence": "方案取舍征询；discuss 原型例句少，选择型问句缺少同构样本。"},
    28: {"cause": "boundary_adjacent", "disposition": "boundary_review", "rule_ref": "R1-D1 / R1-D3", "evidence": "问“能不能纠正”是判断征询；correct 纠正对象语义与 discuss 相邻。"},
    32: {"cause": "boundary_adjacent", "disposition": "boundary_review", "rule_ref": "R2 / reset policy", "evidence": "明确撤回前述建议是 reset；样本补充对象带来 expand 相邻语义。"},
    34: {"cause": "prototype_sparse", "disposition": "keep_expected", "rule_ref": "N/A", "evidence": "“放弃方向”是 reset；否定句结构被 correct 原型吸引。"},
    35: {"cause": "boundary_adjacent", "disposition": "boundary_review", "rule_ref": "R1-D2 / reset policy", "evidence": "停止外部标签流是 reset；流程治理措辞与 meta 相邻。"},
    37: {"cause": "boundary_adjacent", "disposition": "boundary_review", "rule_ref": "R1-D2 / R2", "evidence": "要求后续条目附选项是 meta 工作规则；追加规则要素与 expand 相邻。"},
    40: {"cause": "prototype_sparse", "disposition": "keep_expected", "rule_ref": "N/A", "evidence": "改变工作方式是 meta；流程结果陈述向 execute 原型漂移。"},
}

ACTION_BY_CAUSE = {
    "prototype_sparse": "保留离线夹具；未取得真实样本与授权前，不扩充 exemplar、不调温度或阈值。",
    "context_missing": "真实链路只在 pending 短语/目标可证时绑定 continue；证据不足交澄清。",
    "boundary_adjacent": "先复核 R1/R2/R3 规则边界与夹具句义，再判断是否需要规则短语或原型调整。",
    "fixture_ambiguity": "先人工或规则复核夹具标签；标签未确认前不反向修改分类器。",
}


def load_replay() -> list[dict]:
    return [json.loads(line) for line in REPLAY.read_text(encoding="utf-8").splitlines() if line.strip()]


def review_rows(rows: list[dict]) -> list[dict]:
    reviewed: list[dict] = []
    for row in rows:
        if row["match"]:
            continue
        note = REVIEW_TABLE[row["i"]]
        reviewed.append({
            **row,
            "cause": note["cause"],
            "disposition": note["disposition"],
            "rule_ref": note["rule_ref"],
            "review_evidence": note["evidence"],
            "next_action": ACTION_BY_CAUSE[note["cause"]],
        })
    return reviewed


def write_review(rows: list[dict]) -> None:
    with REVIEW.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def write_report(rows: list[dict]) -> None:
    by_cause: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_cause[row["cause"]].append(row)

    lines = [
        "# 合成夹具回放未命中复核（2026-12-13）",
        "",
        f"- 回放记录：`{REPLAY.relative_to(REPO_ROOT)}`",
        f"- 复核台账：`{REVIEW.relative_to(REPO_ROOT)}`",
        f"- 未命中：{len(rows)}；本报告只做归因与下一步口径，不改原型、规则短语、策略表或派发逻辑。",
        "",
        "## 1. 归因分布",
        "",
        "| 归因 | 数量 | 处置口径 |",
        "|---|---:|---|",
    ]
    for cause, items in sorted(by_cause.items()):
        lines.append(f"| {cause} | {len(items)} | {ACTION_BY_CAUSE[cause]} |")

    lines.extend(["", "## 2. 逐条复核", "", "| i | 预期 | 预测 | 归因 | 规则参照 | 处置 | 文本 |", "|---:|---|---|---|---|---|---|"])
    for row in rows:
        lines.append(
            f"| {row['i']} | {row['expected']} | {row['predicted']} | {row['cause']} | {row['rule_ref']} | {row['disposition']} | {row['text']} |"
        )

    lines.extend([
        "",
        "## 3. 结论",
        "",
        "- `context_missing` 的 continue 句子不能用单句原型结果替代 pending 裁定。",
        "- `boundary_adjacent` 条目先回到 R1/R2/R3 规则文档复核，不直接补关键词。",
        "- `prototype_sparse` 记录为样本覆盖缺口；原型 exemplar、类别平衡和阈值调整仍需真实样本与授权前提。",
        "- `fixture_ambiguity` 条目先确认夹具标签，分类器改动必须排在标签复核之后。",
    ])
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    rows = review_rows(load_replay())
    write_review(rows)
    write_report(rows)
    print(f"reviewed={len(rows)} output={REVIEW}")


if __name__ == "__main__":
    main()
