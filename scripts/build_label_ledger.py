"""意图标签边界与泄漏台账生成（只读审计，第 4 步前置）。

口径：只清点重复文本、原型 exemplar 原话泄漏与类目样本分布，记录待裁定边界；
不生成新标签、不重训分类器、不改校准集。

用法：
    .venv/bin/python scripts/build_label_ledger.py
"""
from __future__ import annotations

import collections
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "experiments" / "intent_engine" / "live" / "intent_labels.jsonl"
OUT = ROOT / "docs" / "intent_audit" / "label_boundary_leakage.md"


def main() -> None:
    rows: list[dict] = []
    for line in LABELS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("{") or "_meta" in line[:30]:
            continue
        row = json.loads(line)
        if "label" in row:
            rows.append(row)

    texts = [r["text"] for r in rows]
    unique = set(texts)
    duplicates = sorted({t for t in texts if texts.count(t) > 1})

    from liquid_loop.intent import userintent

    exemplars = {e for tup in userintent.EXEMPLARS.values() for e in tup}
    leakage = sorted(t for t in texts if t in exemplars)

    by_label: dict[str, list[str]] = collections.defaultdict(list)
    for r in rows:
        by_label[r["label"]].append(r["text"])

    lines: list[str] = []
    lines.append("# 意图标签边界与泄漏台账（只读审计 · 第 4 步前置，不改训练样本）")
    lines.append("")
    lines.append(f"- 数据源：`{LABELS.relative_to(ROOT)}`（{len(rows)} 条，标注为模型单句判断、未经人工复核）")
    lines.append("- 口径：本台账只做重复 / 原型原话泄漏清点与类目边界记录；不生成新标签、不重训分类器。")
    lines.append("")
    lines.append("## 重复文本")
    lines.append(f"- 总条数 {len(rows)}；唯一文本 {len(unique)}；重复 {len(texts) - len(unique)} 条。")
    for t in duplicates:
        labels = [r["label"] for r in rows if r["text"] == t]
        lines.append(f"- `{t[:50]}` ×{texts.count(t)} labels={labels}")
    lines.append("")
    lines.append("## 原型 exemplar 原话泄漏（校准集含原型例句）")
    lines.append(f"- 命中 {len(leakage)} 条；这些句子与 `userintent.EXEMPLARS` 字面相同，分类时近似见过答案，不能计入校准覆盖率。")
    for t in leakage:
        labels = [r["label"] for r in rows if r["text"] == t]
        lines.append(f"- `{t[:50]}` label={labels}")
    lines.append("")
    lines.append("## 类目样本分布（小类分位数无统计意义）")
    for k, v in sorted(by_label.items(), key=lambda kv: -len(kv[1])):
        lines.append(f"- `{k}`：{len(v)}")
    lines.append("")
    lines.append("## 待裁定边界（来自审计 REPORT.md 16 条分歧）")
    lines.append("- `correct / meta / discuss`：纠正事实 vs 改工作方式 vs 征询判断，定义重叠。")
    lines.append("- `execute / expand`：执行既定方案 vs 在方案上追加要素。")
    lines.append("- `continue / execute`：推进未完事项 vs 下达全量动作。")
    lines.append("- `reset`：训练样本为 0，零样本类目，分类器无法学到区分。")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"written {OUT.relative_to(ROOT)}: rows={len(rows)} unique={len(unique)} leakage={len(leakage)}")


if __name__ == "__main__":
    main()
