"""校准标注集清洗（只读审计附加参考集，不进生产 / 训练路径）。

口径（与 docs/intent_audit/label_boundary_leakage.md 对账一致）：
  1. 按 text 去重：同一文本保留首次出现行，后续重复行标记 `duplicate`。
  2. 原型原话泄漏剔除：text（strip 后）与 `liquid_loop.intent.userintent.EXEMPLARS`
     逐字相同的行标记 `exemplar_leak`；首次出现行若泄漏同样剔除。
  3. 两类问题同时命中的行 reason 记为 `duplicate+exemplar_leak`。

硬边界：
  - 只读 `live/intent_labels.jsonl`，不写 live/，不动 `live/head.npz`。
  - 不重训、不生成软标签、不改任何生产分类读取路径；本脚本产物仅为附加参考。
  - 幂等：重复运行产物字节一致；仅依赖标准库 + 仓库已登记依赖。

用法（仓库根目录）：
  .venv/bin/python experiments/intent_engine/audit_20261212/clean_calibration.py

产物：
  calibration_clean.jsonl          清洗后保留行（仅 label 行，按原 i 升序）
  calibration_clean_ledger.json    被移除行台账 + 汇总计数 + 原始 _meta 元数据
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

HERE = Path(__file__).parent
INPUT = ROOT / "experiments/intent_engine/live/intent_labels.jsonl"
OUT_JSONL = HERE / "calibration_clean.jsonl"
OUT_LEDGER = HERE / "calibration_clean_ledger.json"


def load_rows() -> tuple[dict | None, list[dict]]:
    """读取原始 jsonl；返回 (_meta 行原样 dict, label 行列表)。"""
    meta: dict | None = None
    rows: list[dict] = []
    for raw in INPUT.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        d = json.loads(line)
        if "_meta" in d:
            meta = d  # 原样保留到台账元数据，不做改写
            continue
        if "label" in d:
            rows.append(d)
    rows.sort(key=lambda r: r["i"])
    return meta, rows


def exemplar_set() -> set[str]:
    from liquid_loop.intent.userintent import EXEMPLARS

    return {ex for tup in EXEMPLARS.values() for ex in tup}


def clean() -> tuple[list[dict], list[dict], dict]:
    meta, rows = load_rows()
    exemplars = exemplar_set()

    first_i: dict[str, int] = {}
    for r in rows:
        first_i.setdefault(r["text"], r["i"])

    leak_i = {r["i"] for r in rows if r["text"].strip() in exemplars}

    kept: list[dict] = []
    removed: list[dict] = []

    for r in rows:
        i, text, label = r["i"], r["text"], r["label"]
        is_dup = first_i[text] != i
        is_leak = i in leak_i

        if not is_dup and not is_leak:
            kept.append(r)
            continue

        reasons: list[str] = []
        if is_dup:
            reasons.append("duplicate")
        if is_leak:
            reasons.append("exemplar_leak")

        first = first_i[text]
        first_survives = first not in leak_i  # 首行非泄漏即保留；否则该文本无保留行
        kept_i = first if first_survives else None

        removed.append({
            "i": i,
            "text": text,
            "label": label,
            "reason": "+".join(reasons),
            "reasons": reasons,
            "first_i": first,
            "kept_i": kept_i,
            "kept_survives": first_survives,
        })

    removed.sort(key=lambda x: x["i"])

    dup_n = sum("duplicate" in x["reasons"] for x in removed)
    leak_n = sum("exemplar_leak" in x["reasons"] for x in removed)
    overlap_n = sum(len(x["reasons"]) == 2 for x in removed)
    removed_n = len(removed)
    clean_n = len(kept)

    summary = {
        "source_file": str(INPUT.relative_to(ROOT)),
        "input_lines": len(rows) + (1 if meta is not None else 0),
        "label_rows": len(rows),
        "meta_preserved": meta is not None,
        "unique_texts": len({r["text"] for r in rows}),
        "duplicate_removed": dup_n,
        "exemplar_leak_removed": leak_n,
        "overlap_rows": overlap_n,
        "removed_total": removed_n,
        "clean_rows": clean_n,
        "exemplar_match": "strip_exact",
        "closure": {
            "label_rows == clean_rows + removed_total": len(rows) == clean_n + removed_n,
            "duplicate + leak - overlap == removed_total":
                dup_n + leak_n - overlap_n == removed_n,
        },
    }

    # 对账闭合断言：口径不平直接报错，不产出半成品台账。
    assert summary["closure"]["label_rows == clean_rows + removed_total"]
    assert summary["closure"]["duplicate + leak - overlap == removed_total"]

    ledger = {
        "meta": meta,
        "summary": summary,
        "removed": removed,
    }
    return kept, removed, ledger


def write_outputs(kept: list[dict], ledger: dict) -> None:
    # jsonl：保留行按原 i 升序，字段顺序固定，保证幂等字节一致。
    OUT_JSONL.write_text(
        "".join(
            json.dumps({"i": r["i"], "text": r["text"], "label": r["label"]},
                       ensure_ascii=False) + "\n"
            for r in kept
        ),
        encoding="utf-8",
    )
    OUT_LEDGER.write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    kept, _, ledger = clean()
    write_outputs(kept, ledger)
    s = ledger["summary"]
    print(json.dumps(s, ensure_ascii=False, indent=2))
    print(f"clean -> {OUT_JSONL.relative_to(ROOT)} ({s['clean_rows']} rows)")
    print(f"ledger -> {OUT_LEDGER.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
