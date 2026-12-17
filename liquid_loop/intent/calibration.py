"""保形校准样本采集：把分类器概率分布落盘，待真实标签确认后喂给 conformal.calibrate。

边界：
- 只追加记录，不判标签对错；未确认行（pending）不进入校准样本；
- 零 LLM、零向量；probs 来自 userintent 字面分类；
- 样本必须来自真实对话/写入流，本模块不生成、不编造标注 case。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

DEFAULT_LOG = "/Volumes/Fishbook/液环/liquidloop-state/intent_calibration.jsonl"


def _path(log: str | None) -> Path:
    return Path(log or os.environ.get("LIQUID_INTENT_CALIBRATION_LOG", DEFAULT_LOG))


def record(probs: dict, label: str = "", pending: bool = True,
           log: str | None = None) -> dict | None:
    """追加一条校准候选。label 为空时记为 pending，不参与校准。

    写入失败返回 None（fail-open），不抛给调用方。
    """
    try:
        row = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "probs": {
                (k.value if hasattr(k, "value") else str(k)): float(v)
                for k, v in probs.items()
            },
            "label": str(label or ""),
            "pending": bool(pending),
        }
        p = _path(log)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row
    except Exception:
        return None


def load_samples(log: str | None = None) -> list[tuple[dict, str]]:
    """返回 ``[(probs, label)]``，仅含已确认行（label 非空、pending=False）。"""
    p = _path(log)
    if not p.is_file():
        return []
    out: list[tuple[dict, str]] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        label = str(r.get("label") or "")
        if not label or r.get("pending", True):
            continue
        out.append(({str(k): float(v) for k, v in r["probs"].items()}, label))
    return out
