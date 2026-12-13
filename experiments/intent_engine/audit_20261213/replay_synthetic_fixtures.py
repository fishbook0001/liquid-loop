"""离线回放隔离合成意图夹具。

只记录原型分类、规则兜底、置信度、margin、熵和预期标签对比；不写 live 样本、
不更新原型、不触发训练或阈值标定。上下文依赖句使用固定 pending 占位，便于
复现“有开放任务”的规划层快照；单句不可解的邻界句仍应回到澄清口径。
"""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from liquid_loop_orchestrator.intent_plan import _ambiguity_metrics, classify_turn

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURE = REPO_ROOT / "experiments/intent_engine/audit_20261213/synthetic_intent_fixtures.jsonl"
REPLAY = REPO_ROOT / "experiments/intent_engine/audit_20261213/fixture_replay.jsonl"
SUMMARY = REPO_ROOT / "docs/intent_audit/synthetic_fixture_replay_20261213.md"
PENDING_TARGET = "离线意图夹具回放"


class ReplayContext:
    def __init__(self, pending: list[str]) -> None:
        self.pending = pending
        self.turns: list[object] = []


def load_rows() -> list[dict]:
    return [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]


def replay_row(row: dict) -> dict:
    context = ReplayContext([PENDING_TARGET] if row["context_required"] else [])
    predicted, confidence, probs = classify_turn(row["text"], context=context)
    metrics = _ambiguity_metrics(probs)
    ordered = sorted(((label, float(score)) for label, score in probs.items()), key=lambda item: -item[1])
    return {
        "i": row["i"],
        "expected": row["label"],
        "predicted": predicted,
        "match": predicted == row["label"],
        "confidence": round(confidence, 6),
        "margin": round(metrics["margin"], 6),
        "entropy": round(metrics["entropy"], 6),
        "top1": ordered[0][0] if ordered else "",
        "top2": ordered[1][0] if len(ordered) > 1 else "",
        "rule_fallback": confidence == 0.0,
        "context_required": row["context_required"],
        "scenario": row["scenario"],
        "text": row["text"],
        "probs": {label: round(score, 6) for label, score in ordered[:3]},
    }


def write_replay(rows: list[dict]) -> list[dict]:
    replay = [replay_row(row) for row in rows]
    with REPLAY.open("w", encoding="utf-8") as fh:
        for row in replay:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return replay


def write_summary(replay: list[dict]) -> None:
    total = len(replay)
    matches = sum(row["match"] for row in replay)
    by_label: dict[str, list[dict]] = defaultdict(list)
    for row in replay:
        by_label[row["expected"]].append(row)

    lines = [
        "# 合成意图夹具离线回放（2026-12-13）",
        "",
        f"- 夹具：`{FIXTURE.relative_to(REPO_ROOT)}`",
        f"- 回放记录：`{REPLAY.relative_to(REPO_ROOT)}`",
        f"- 样本数：{total}；预期命中：{matches}；未命中：{total - matches}。",
        "- 边界：本回放只作离线回归；不更新 `live/`、原型、`head.npz`、策略表或派发逻辑；不用于阈值标定或训练。",
        "",
        "## 1. 分标签结果",
        "",
        "| 预期标签 | 总数 | 命中 | 未命中 |",
        "|---|---:|---:|---:|",
    ]
    for label in sorted(by_label):
        rows = by_label[label]
        hit = sum(row["match"] for row in rows)
        lines.append(f"| {label} | {len(rows)} | {hit} | {len(rows) - hit} |")

    mismatches = [row for row in replay if not row["match"]]
    ambiguous = [row for row in replay if row["margin"] < 0.10 or row["entropy"] >= 0.80]
    lines.extend([
        "",
        "## 2. 未命中记录",
        "",
    ])
    if mismatches:
        lines.extend(["| i | 预期 | 预测 | margin | 熵 | 文本 |", "|---:|---|---|---:|---:|---|"])
        for row in mismatches:
            lines.append(
                f"| {row['i']} | {row['expected']} | {row['predicted']} | {row['margin']} | {row['entropy']} | {row['text']} |"
            )
    else:
        lines.append("无未命中记录。")

    lines.extend(["", "## 3. 低 margin / 高熵记录", ""])
    if ambiguous:
        lines.extend(["| i | 预期 | 预测 | margin | 熵 | 上下文依赖 | 文本 |", "|---:|---|---|---:|---:|---|---|"])
        for row in ambiguous:
            lines.append(
                f"| {row['i']} | {row['expected']} | {row['predicted']} | {row['margin']} | {row['entropy']} | {row['context_required']} | {row['text']} |"
            )
    else:
        lines.append("无低 margin 或高熵记录。")

    lines.extend([
        "",
        "## 4. 后续口径",
        "",
        "- 未命中样本保留在回放记录中；先区分原型样本稀疏、上下文缺失和夹具标签歧义，复核前不改规则短语、原型或派发逻辑。",
        "- `context_required=true` 的句子必须结合 pending 复核；固定占位 pending 只用于离线复现。",
        "- 真实外部样本、类别平衡、OOD 阈值和重训仍需单独授权与隔离样本前提。",
    ])
    SUMMARY.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    rows = load_rows()
    replay = write_replay(rows)
    write_summary(replay)
    print(f"replay={len(replay)} match={sum(row['match'] for row in replay)} output={REPLAY}")


if __name__ == "__main__":
    main()
