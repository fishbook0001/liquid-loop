"""StructMem 落地原语：结构化事件记忆的三条确定性机制。

## 输入 / 输出槽位
- 输入：事件 facts 与 interactions、锚点集合；输出结构化记录与周期整合后的跨事件摘要。

## 现行判定条件
- 双视角绑定：facts 与 interactions 写入同一条记录、共用来源时间戳；``mentioned_at`` 与 ``ts`` 分开存。
- 周期整合：缓冲区攒够 ``window_seconds`` 后批量处理，按锚点召回最近 ``seed_k`` 条历史种子再合成摘要。
- 伪关系抑制：一组事件共享 ≥ ``min_shared`` 个锚点且跨度 ≤ ``max_span`` 才允许合成；不满足留在缓冲区。
- 纯 stdlib、确定性、无网络；不做需要 LLM 的提示词抽取。

## 历史与边界依据
- 军师 20261205_StructMem；来源 arXiv:2604.21748 / ACL 2026 short StructMem。
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

_TOKEN = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]")


def _tokens(text: str) -> set[str]:
    return set(_TOKEN.findall((text or "").lower()))


def _now() -> float:
    return time.time()


def _parse_ts(value) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    try:
        return float(s)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:19], fmt).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    return 0.0


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class StructuredMemory:
    """事件级绑定 + 周期整合的两层记忆。"""

    def __init__(self, path: str | Path | None = None, window_seconds: int = 3600,
                 seed_k: int = 15, min_shared: int = 2, max_span: int = 7 * 86400):
        self.path = Path(path) if path else None
        self.window_seconds = int(window_seconds)
        self.seed_k = int(seed_k)
        self.min_shared = int(min_shared)
        self.max_span = int(max_span)
        self.events: list[dict] = []
        self.summaries: list[dict] = []
        self._seq = 0
        self._load()

    # ── 持久化 ───────────────────────────────────────────────
    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return
        self.events = raw.get("events") or []
        self.summaries = raw.get("summaries") or []
        self._seq = int(raw.get("seq") or len(self.events))

    def _flush(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.as_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    # ── 写入 ─────────────────────────────────────────────────
    def add_event(self, event: dict) -> dict:
        """事件级双视角绑定。facts / interactions 各存一套，共用来源时间戳。"""
        facts = [f for f in (event.get("facts") or []) if isinstance(f, (dict, str))]
        inter = [i for i in (event.get("interactions") or []) if isinstance(i, (dict, str))]
        if not facts and not inter:
            return {"ok": False, "reason": "empty_event"}
        ts = _parse_ts(event.get("ts")) or _now()
        mentioned = _parse_ts(event.get("mentioned_at")) or ts
        self._seq += 1
        rec = {
            "id": event.get("id") or "ev-%06d" % self._seq,
            "ts": ts,
            "mentioned_at": mentioned,
            "source": event.get("source") or "",
            "conflict": bool(event.get("conflict", False)),
            "facts": [self._norm_unit(f) for f in facts],
            "interactions": [self._norm_unit(i) for i in inter],
            "anchors": sorted(set(self._anchors(event))),
            "consumed": False,
        }
        self.events.append(rec)
        self._flush()
        return {"ok": True, "id": rec["id"], "anchors": rec["anchors"]}

    @staticmethod
    def _norm_unit(u) -> dict:
        if isinstance(u, str):
            return {"kind": "fact", "text": u, "entities": []}
        return {
            "kind": u.get("kind") or "fact",
            "text": u.get("text") or "",
            "entities": list(u.get("entities") or []),
        }

    def _anchors(self, event: dict) -> list[str]:
        out: list[str] = []
        for bucket in ("facts", "interactions"):
            for u in event.get(bucket) or []:
                if isinstance(u, dict):
                    out.extend(str(e) for e in (u.get("entities") or []) if e)
                    out.extend(str(p) for p in (u.get("with") or []) if p)
        out.extend(str(a) for a in (event.get("anchors") or []) if a)
        return out

    # ── 周期整合 ─────────────────────────────────────────────
    def pending(self, now: float | None = None) -> list[dict]:
        now = now or _now()
        return [e for e in self.events
                if not e.get("consumed") and now - e["ts"] >= 0]

    def consolidate(self, now: float | None = None, force: bool = False) -> dict:
        """窗口攒够后批量合成跨事件摘要；不满足约束的留在缓冲区。"""
        now = now or _now()
        pending = [e for e in self.events if not e.get("consumed")]
        if not pending:
            return {"ok": True, "summaries": [], "consumed": 0, "skipped": 0, "reason": "empty_buffer"}
        if not force:
            oldest = min(e["ts"] for e in pending)
            if now - oldest < self.window_seconds:
                return {"ok": True, "summaries": [], "consumed": 0, "skipped": len(pending),
                        "reason": "window_not_reached"}

        groups: dict[str, list[dict]] = {}
        for ev in pending:
            for a in ev.get("anchors") or []:
                groups.setdefault(a, []).append(ev)

        made: list[dict] = []
        used: set[str] = set()
        for anchor, evs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            fresh = [e for e in evs if e["id"] not in used]
            if len(fresh) < 2:
                continue
            fresh.sort(key=lambda e: e["ts"])
            span = fresh[-1]["ts"] - fresh[0]["ts"]
            shared = set(fresh[0].get("anchors") or [])
            for e in fresh[1:]:
                shared &= set(e.get("anchors") or [])
            if len(shared) < self.min_shared or span > self.max_span:
                continue
            seeds = self._seeds(shared, exclude={e["id"] for e in fresh})
            made.append(self._summarize(fresh, sorted(shared), seeds))
            used.update(e["id"] for e in fresh)

        for e in self.events:
            if e["id"] in used:
                e["consumed"] = True
        self.summaries.extend(made)
        self._flush()
        return {"ok": True, "summaries": made, "consumed": len(used),
                "skipped": len(pending) - len(used)}

    def _seeds(self, anchors: set[str], exclude: set[str]) -> list[dict]:
        pool = [e for e in self.events if e["id"] not in exclude]
        scored = []
        for e in pool:
            hit = len(anchors & set(e.get("anchors") or []))
            if hit:
                scored.append((hit, e["ts"], e))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        return [{"id": e["id"], "ts": e["ts"], "hit": hit}
                for hit, _, e in scored[: self.seed_k]]

    def _summarize(self, evs: list[dict], anchors: list[str], seeds: list[dict]) -> dict:
        facts, inters, fact_records = [], [], []
        for e in evs:
            eid = e["id"]
            for f in e.get("facts") or []:
                if f.get("text"):
                    facts.append(f["text"])
                    fact_records.append({"event": eid, "text": f["text"]})
            for i in e.get("interactions") or []:
                if i.get("text"):
                    inters.append("%s：%s" % (i.get("kind"), i["text"]))
        # 冲突双留：摘要保留每个事实的来源事件；unresolved 仅由事件显式 conflict 标记置位，
        # 不做自动语义矛盾推断（避免误判覆盖真实事实）。
        unresolved = any(bool(e.get("conflict")) for e in evs)
        narrative = "在 %s ~ %s 之间，围绕 %s 共 %d 个事件；事实链：%s" % (
            _iso(evs[0]["ts"]), _iso(evs[-1]["ts"]), "、".join(anchors),
            len(evs), " → ".join(facts) or "（无）")
        if inters:
            narrative += "；互动：%s" % "；".join(inters)
        return {
            "id": "sm-%04d" % (len(self.summaries) + 1),
            "members": [e["id"] for e in evs],
            "anchors": anchors,
            "span": {"start": _iso(evs[0]["ts"]), "end": _iso(evs[-1]["ts"])},
            "narrative": narrative,
            "fact_records": fact_records,
            "unresolved": unresolved,
            "seeds": seeds,
            "n_events": len(evs),
        }

    # ── 读出 ─────────────────────────────────────────────────
    def recall(self, query: str, top_k: int = 5) -> list[dict]:
        """先摘要层、后细粒度条目；同分时摘要优先（跨事件关系更省 token）。"""
        q = _tokens(query)
        scored = []
        for s in self.summaries:
            hit = len(q & _tokens(s["narrative"]))
            if hit:
                scored.append((hit, 1, s["narrative"], {"type": "summary", "id": s["id"]}))
        for e in self.events:
            text = " ".join([u.get("text", "") for u in (e.get("facts") or []) + (e.get("interactions") or [])])
            hit = len(q & _tokens(text))
            if hit:
                scored.append((hit, 0, text, {"type": "event", "id": e["id"]}))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        return [{"score": h, "text": t, **meta} for h, _, t, meta in scored[:top_k]]

    def as_dict(self) -> dict:
        return {"events": self.events, "summaries": self.summaries, "seq": self._seq}


# ── 接线层（稳定外部符号，禁在别处复制业务逻辑） ─────────────
def add_event(path, event: dict) -> dict:
    """薄封装：写入一条结构化事件。"""
    return StructuredMemory(path).add_event(event)


def consolidate_events(path, now: float | None = None, force: bool = False) -> dict:
    """薄封装：合并结构化事件。"""
    return StructuredMemory(path).consolidate(now=now, force=force)


def recall_events(path, query: str, top_k: int = 5) -> list[dict]:
    """薄封装：按查询召回结构化事件。"""
    return StructuredMemory(path).recall(query, top_k=top_k)
