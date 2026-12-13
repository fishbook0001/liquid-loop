"""OOD 原型相似度分布探针（离线只读，不改生产阈值）。

用法：
  cd /Volumes/Fishbook/液环/liquidloop-core
  .venv/bin/python experiments/intent_engine/audit_20261212/ood_similarity_probe.py \
      [--ood ood_samples.jsonl] --out experiments/intent_engine/audit_20261212/ood_similarity_stats.json

输入：
  ID 集：``calibration_clean.jsonl``（每行 ``{"i", "text", "label"}``）。
  OOD 集（可选）：每行 ``{"text": ...}``；缺省时只输出 ID 分布，并标记 OOD 样本缺失。

边界：本脚本只统计 ``prototype_similarity`` 的最大余弦相似度，不回填
``OOD_MIN_SIMILARITY``，不改原型池、分类器或规划派发。阈值必须在分离的 ID / OOD
样本分布上复核重叠后再定。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from liquid_loop.intent import semantic, userintent  # noqa: E402


def quantile(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    if not xs:
        return 0.0
    k = (len(xs) - 1) * p
    f = int(k)
    c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def load_rows(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def distribution(rows: list[dict], matcher) -> dict:
    values: list[float] = []
    by_label: dict[str, list[float]] = {}
    for row in rows:
        sims = userintent.prototype_similarity(row["text"], matcher)
        top = max(sims, key=lambda k: sims[k])
        mx = float(sims[top])
        values.append(mx)
        label = row.get("label") or "_unlabeled"
        by_label.setdefault(label, []).append(mx)

    per_label = {
        label: {
            "n": len(xs),
            "min": round(min(xs), 4),
            "median": round(quantile(xs, 0.5), 4),
            "max": round(max(xs), 4),
        }
        for label, xs in sorted(by_label.items())
    }
    return {
        "n": len(values),
        "min": round(min(values), 4) if values else None,
        "p25": round(quantile(values, 0.25), 4) if values else None,
        "median": round(quantile(values, 0.5), 4) if values else None,
        "p75": round(quantile(values, 0.75), 4) if values else None,
        "max": round(max(values), 4) if values else None,
        "per_label": per_label,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", default=str(ROOT / "experiments/intent_engine/audit_20261212/calibration_clean.jsonl"))
    ap.add_argument("--ood", default="")
    ap.add_argument("--out", default=str(ROOT / "experiments/intent_engine/audit_20261212/ood_similarity_stats.json"))
    args = ap.parse_args()

    available, reason = semantic.semantic_available()
    if not available:
        print(f"semantic matcher unavailable: {reason}")
        return 1

    matcher = semantic.SemanticMatcher()
    id_rows = load_rows(Path(args.id))
    stats: dict = {
        "id": distribution(id_rows, matcher),
        "ood": None,
        "note": "OOD 样本缺失时不得回填 OOD_MIN_SIMILARITY；需补充无关领域语句并复核 ID/OOD 相似度重叠。",
    }

    if args.ood:
        ood_rows = load_rows(Path(args.ood))
        stats["ood"] = distribution(ood_rows, matcher)
        stats["ood_source"] = str(Path(args.ood))
        stats["note"] = (
            "OOD 为离线合成探针，只用于分布对照，不代表真实运行环境；"
            "不得据此回填生产 `OOD_MIN_SIMILARITY`，阈值仍需真实分离 OOD 样本复核。"
        )
    else:
        stats["note"] = (
            "未提供 OOD 文件：仅有 ID 分布，无法标定阈值；"
            "需补充与意图领域无关的语句样本，复核 ID/OOD 相似度重叠后再回填阈值。"
        )

    out = Path(args.out)
    out.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {out}")
    print(json.dumps(stats["id"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
