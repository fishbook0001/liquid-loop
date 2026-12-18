"""持久化覆盖率式新颖度闸门：经验重复条目的硬去重。

## 输入 / 输出槽位
- 输入：任务类型标签 + 调用路径组成的覆盖单元；输出 novel（奖励 1）/ 重复（奖励 0）判定与首次覆盖条目 id。

## 现行判定条件
- 覆盖集持久化，跨进程、跨重启不回退；命中至少一个从未覆盖单元 = novel；重复条目回指首次覆盖条目 id，去重而非丢弃。
- 不做自由文本 token 化；纯 stdlib、确定性、零 LLM；供 8790 投喂前去重。

## 历史与边界依据
- 军师 20261205_JAMEL；来源 arXiv:2606.01528；借用论文覆盖率判据结构，不用浏览器覆盖率、不训练策略模型。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

_TOKEN = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]")
_DEFAULT_UNITS = ("task_tags", "invocation")


def _units_of(item: dict, fields) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for f in fields:
        v = item.get(f)
        if v is None:
            continue
        vals = v if isinstance(v, (list, tuple, set)) else [v]
        for raw in vals:
            text = str(raw or "").lower()
            if f == "invocation":
                # 调用路径整体算一个单元，避免同名函数被拆散后误判为新颖
                if text:
                    out.add((f, text.strip()))
                continue
            for t in _TOKEN.findall(text):
                out.add((f, t))
    return out


class CoverageNoveltyGate:
    """持久覆盖集 + 二值新颖度判定。"""

    def __init__(self, path: str | Path | None = None, units=_DEFAULT_UNITS):
        self.path = Path(path) if path else None
        self.units = tuple(units)
        self.covered: set[tuple[str, str]] = set()
        self.owner: dict[str, str] = {}   # signature -> 首次覆盖它的 item id
        self.seen = 0
        self._load()

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return
        self.covered = {(k, v) for k, v in (raw.get("covered") or [])}
        self.owner = dict(raw.get("owner") or {})
        self.seen = int(raw.get("seen") or 0)

    def _flush(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        payload = {
            "covered": sorted([list(x) for x in self.covered]),
            "owner": self.owner,
            "seen": self.seen,
        }
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def observe(self, item: dict) -> dict:
        """判定一条经验是否带来新的覆盖；返回二值奖励与回指。"""
        sig_units = _units_of(item, self.units)
        if not sig_units:
            return {"ok": False, "reason": "no_units", "novel": False, "reward": 0}
        sig = "|".join(sorted("%s:%s" % (k, v) for k, v in sig_units))
        new_units = sorted(sig_units - self.covered)
        novel = bool(new_units)
        dup_of = None if novel else self.owner.get(sig)
        if novel:
            item_id = str(item.get("id") or "it-%06d" % (self.seen + 1))
            self.covered |= sig_units
            self.owner.setdefault(sig, item_id)
        else:
            item_id = str(item.get("id") or "")
        self.seen += 1
        self._flush()
        return {
            "ok": True,
            "id": item_id,
            "novel": novel,
            "reward": 1 if novel else 0,
            "new_units": [{"field": k, "value": v} for k, v in new_units[:20]],
            "n_new": len(new_units),
            "coverage": len(self.covered),
            "duplicate_of": dup_of,
        }

    def report(self) -> dict:
        by_kind: dict[str, int] = {}
        for k, _ in self.covered:
            by_kind[k] = by_kind.get(k, 0) + 1
        return {"ok": True, "items_seen": self.seen, "coverage": len(self.covered),
                "by_kind": by_kind, "signatures": len(self.owner)}


# ── 接线层（稳定外部符号） ───────────────────────────────────
def observe_novelty(path, item: dict, units=None) -> dict:
    """薄封装：委托 CoverageNoveltyGate.observe。"""
    return CoverageNoveltyGate(path, units=units or _DEFAULT_UNITS).observe(item)


def coverage_report(path, units=None) -> dict:
    """薄封装：委托 CoverageNoveltyGate.report。"""
    return CoverageNoveltyGate(path, units=units or _DEFAULT_UNITS).report()
