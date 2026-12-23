"""意图 exemplar 短语注册表：短语成员资格的强化 / 衰减（规则内自适应）。

## 输入 / 输出槽位
- 输入：一条分类结局（类别 label、命中短语、margin、probs、结局 outcome）。
- 条目字段：``class`` 类别、``phrase`` 短语、``status`` 成员资格、``confirmed`` /
  ``corrected`` 计数、``last_outcome``、``last_margin``、``last_ts``、``source``、``note``。
- 输出：状态机决策 promote / demote / retire / keep，以及迁移后的 ``status``。
- 候选范围：``stable`` 短语参与分类打分；``provisional`` / ``retired`` 不参与。

## 现行判定条件（纯计数 + 分差，无训练、无模型、无向量）
- provisional → stable：同一短语绑定同一类别，``confirmed ≥ PROMOTE_MIN_CONFIRMED``
  且 ``last_margin ≥ PROMOTE_MIN_MARGIN``。
- stable → provisional：出现 1 次 ``corrected``。
- provisional → retired：``corrected ≥ 2``；retired 退出打分候选，记录保留供复盘。
- ``pending`` 结局不推定 ``confirmed``；频次不等于正确。
- 只调整短语成员资格：不新增意图类别；短语保持独立字符串，不做文本融合或加权合并；
  不在线训练、不调温度、不引入模型或向量。注册表禁用、损坏或缺字段时回落静态基线，
  行为与未接入时一致。

## 历史与边界依据
- 设计依据：``docs/intent_evolution_closed_loop_20261218.md``。
- 结局流与记忆覆写影子层（``shadow.py``）分文件、分口径，互不串用。
- 晋级阈值为待真实日志标定的默认值，不是最优值；落地时对 18 条 gate case 与侧车
  历史日志复核后定值。
"""

from __future__ import annotations

import copy
import logging
import hashlib
import json
import os
import time
from pathlib import Path

from . import userintent

DEFAULT_REGISTRY = "/Volumes/Fishbook/液环/liquidloop-state/intent_exemplar_registry.json"
DEFAULT_OUTCOME_LOG = "/Volumes/Fishbook/液环/liquidloop-state/intent_exemplar_outcomes.jsonl"

PROVISIONAL = "provisional"
STABLE = "stable"
RETIRED = "retired"

PENDING = "pending"
CONFIRMED = "confirmed"
CORRECTED = "corrected"
UNKNOWN = "unknown"

# 晋级门槛（默认值，待真实日志标定，不是最优值）：
# 同一短语绑定同一类别，confirmed 计数达标且最近一次 margin 不低于门槛，才转 stable。
PROMOTE_MIN_CONFIRMED = 3
PROMOTE_MIN_MARGIN = 0.10


def enabled() -> bool:
    """注册表总开关；显式 ``LIQUID_INTENT_REGISTRY_DISABLE=1`` 时回落静态基线。"""
    return os.environ.get("LIQUID_INTENT_REGISTRY_DISABLE", "0") != "1"


def _registry_path(path: str | Path | None) -> Path:
    return Path(path or os.environ.get("LIQUID_INTENT_REGISTRY_PATH", DEFAULT_REGISTRY))


def _outcome_path(path: str | Path | None) -> Path:
    return Path(path or os.environ.get("LIQUID_INTENT_OUTCOME_LOG", DEFAULT_OUTCOME_LOG))


def _baseline_hash() -> str:
    """静态 EXEMPLARS 基线指纹；基线变更时快照可据此告警。"""
    h = hashlib.sha1()
    for k in sorted(userintent.EXEMPLARS, key=lambda x: x.value):
        h.update(k.value.encode())
        h.update(b"\0")
        for e in userintent.EXEMPLARS[k]:
            h.update(e.encode())
            h.update(b"\0")
    return h.hexdigest()[:12]


def _empty_snapshot() -> dict:
    return {
        "version": 0,
        "baseline_exemplar_hash": _baseline_hash(),
        "entries": [],
        "updated_at": "",
        "changed_by": "rule",
    }


def _class_value(class_value) -> str:
    return class_value.value if isinstance(class_value, userintent.UserIntent) else str(class_value)


def _new_entry(class_value: str, phrase: str, status: str, source: str, note: str = "") -> dict:
    return {
        "class": class_value,
        "phrase": phrase,
        "status": status,
        "confirmed": 0,
        "corrected": 0,
        "last_outcome": "",
        "last_margin": 0.0,
        "last_ts": "",
        "source": source,
        "note": note,
    }


def _find(entries: list[dict], class_value: str, phrase: str) -> dict | None:
    for e in entries:
        if e.get("class") == class_value and e.get("phrase") == phrase:
            return e
    return None


def load(path: str | Path | None = None) -> dict:
    """读取注册表快照；禁用、缺失或损坏时返回空快照（静态基线）。"""
    if not enabled():
        return _empty_snapshot()
    p = _registry_path(path)
    try:
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            entries = [
                e for e in data.get("entries", [])
                if isinstance(e, dict) and e.get("phrase") and e.get("class")
            ]
            return {
                "version": int(data.get("version", 0)),
                "baseline_exemplar_hash": _baseline_hash(),
                "entries": entries,
                "updated_at": str(data.get("updated_at", "")),
                "changed_by": str(data.get("changed_by", "rule")),
            }
    except (AttributeError, OSError, TypeError, ValueError) as e:
        logging.getLogger(__name__).warning("registry snapshot load failed: %s", e)
        pass
    return _empty_snapshot()


def save(snapshot: dict, path: str | Path | None = None) -> bool:
    """写入快照并把上一版本留作 ``.v<old>.json`` 备份；fail-open。"""
    p = _registry_path(path)
    try:
        old_text = p.read_text(encoding="utf-8") if p.is_file() else None
        snap = copy.deepcopy(snapshot)
        snap["version"] = int(snap.get("version", 0)) + 1
        snap["baseline_exemplar_hash"] = _baseline_hash()
        snap["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        snap["changed_by"] = str(snap.get("changed_by", "rule"))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
        if old_text:
            try:
                old_version = int(json.loads(old_text).get("version", 0))
                p.with_suffix(f".v{old_version}.json").write_text(old_text, encoding="utf-8")
            except Exception as e:
                logging.getLogger(__name__).warning("registry backup write failed: %s", e)
                pass
        return True
    except Exception:
        return False


def restore(version: int, path: str | Path | None = None) -> bool:
    """回滚到指定版本备份；备份不存在或损坏返回 False。"""
    p = _registry_path(path)
    backup = p.with_suffix(f".v{version}.json")
    if not backup.is_file():
        return False
    try:
        backup.read_text(encoding="utf-8")  # 先校验可解析
        p.write_text(backup.read_text(encoding="utf-8"), encoding="utf-8")
        return True
    except Exception:
        return False


def stable_phrases(class_value, registry: dict | None = None) -> tuple[str, ...]:
    """某类别的打分候选短语：静态基线 ∪ 注册表 stable 条目；provisional / retired 不参与。"""
    cls = _class_value(class_value)
    snap = registry if registry is not None else load()
    phrases = list(userintent.EXEMPLARS[userintent.UserIntent(cls)])
    for e in snap["entries"]:
        if e.get("class") == cls and e.get("status") == STABLE:
            phrases.append(e["phrase"])
    seen: set[str] = set()
    out: list[str] = []
    for phrase in phrases:
        if phrase not in seen:
            seen.add(phrase)
            out.append(phrase)
    return tuple(out)


def add_entry(class_value, phrase: str, source: str = "manual",
              note: str = "", path: str | Path | None = None) -> dict | None:
    """人工确认入表：manual 来源直接 stable；observed 来源为 provisional。

    重复短语返回既有条目，不重复计数。
    """
    phrase = (phrase or "").strip()
    if not phrase:
        return None
    cls = _class_value(class_value)
    snap = load(path)
    existing = _find(snap["entries"], cls, phrase)
    if existing:
        return existing
    status = STABLE if source == "manual" else PROVISIONAL
    entry = _new_entry(cls, phrase, status, source, note)
    snap["entries"].append(entry)
    save(snap, path)
    return entry


# 对照例（计数 / 分差 → 决策）：
#   provisional，confirmed=3，last_margin=0.12 → promote（转 stable）
#   stable，corrected=1 → demote（回落 provisional）
#   provisional，corrected=2 → retire（退出打分候选，记录保留）
def evaluate(entry: dict) -> str:
    """状态机判定：promote / demote / retire / keep。纯计数 + 分差，无训练。"""
    if entry.get("status") == RETIRED:
        return "keep"
    if entry.get("last_outcome") == CORRECTED:
        return "retire" if int(entry.get("corrected", 0)) >= 2 else "demote"
    if entry.get("status") == PROVISIONAL:
        if (int(entry.get("confirmed", 0)) >= PROMOTE_MIN_CONFIRMED
                and float(entry.get("last_margin", 0.0)) >= PROMOTE_MIN_MARGIN):
            return "promote"
        return "keep"
    if int(entry.get("corrected", 0)) >= 1:
        return "demote"
    return "keep"


def apply_decision(entry: dict[str, str], decision: str) -> str:
    """执行状态迁移，返回迁移后的状态。"""
    if decision == "promote":
        entry["status"] = STABLE
    elif decision == "demote":
        entry["status"] = PROVISIONAL
    elif decision == "retire":
        entry["status"] = RETIRED
    return entry["status"]


def record_turn(label: str, matched_phrase: str, margin: float, probs: dict,
                top_score: float = 0.0, log_id: str = "", outcome: str = PENDING,
                note: str = "", path: str | Path | None = None,
                outcome_log: str | Path | None = None) -> dict | None:
    """追加一条分类结局记录；confirmed / corrected 回写既有条目计数并跑状态机。

    未在注册表中的短语不自动建条目（新短语须人工确认入表）。pending 行只落盘，
    不改动任何计数。
    """
    row = {
        "log_id": log_id or hashlib.sha1(f"{label}|{matched_phrase}|{time.time()}".encode()).hexdigest()[:12],
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "label": label,
        "matched_phrase": matched_phrase or "",
        "probs": {str(k): float(v) for k, v in (probs or {}).items()},
        "top_score": float(top_score or 0.0),
        "margin": float(margin or 0.0),
        "outcome": outcome,
        "outcome_note": note,
    }
    try:
        op = _outcome_path(outcome_log)
        op.parent.mkdir(parents=True, exist_ok=True)
        with op.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        return row  # 落盘失败仍返回内存行；不抛给调用方

    if matched_phrase and outcome in (CONFIRMED, CORRECTED):
        snap = load(path)
        entry = _find(snap["entries"], label, matched_phrase)
        if entry is not None:
            entry["last_outcome"] = outcome
            entry["last_margin"] = row["margin"]
            entry["last_ts"] = row["ts"]
            if outcome == CONFIRMED:
                entry["confirmed"] = int(entry.get("confirmed", 0)) + 1
            else:
                entry["corrected"] = int(entry.get("corrected", 0)) + 1
            apply_decision(entry, evaluate(entry))
            save(snap, path)
    return row
