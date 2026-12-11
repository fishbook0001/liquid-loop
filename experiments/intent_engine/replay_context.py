"""拿真实对话历史回放上下文层。

判据只有一条：含指代的短指令，能不能解到当时真正在说的事。

这里不报准确率——没有人工标注的 gold，报出来就是编。报的是三件事：
  1. 有多少轮带指代、其中多少解得出
  2. 解出来的都落到哪一类（pending / act / entity）
  3. 所有「短句 + 有指代」的样本原样列出，人看一遍就知道错在哪

回放的两档口径（重要）：
  bare       只喂文本序列，不维护 pending、不标未完成
             这是下限：线上没有任务系统时就是这样
  inferred   遇到「继续」类，把上一轮标成未完成再解
             这是近似上限：假定任务状态永远正确

两档之间差多少，就是任务系统值多少钱。

用法：
  PYTHONPATH=. python3 experiments/intent_engine/replay_context.py [--json out.json]
默认读本机 session 的 trajectory.jsonl，可用 --path 指定。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from liquid_loop.intent.context import CONTINUE, Context, SAME
from liquid_loop.intent.perception import feed, perceive_turn

DEFAULT_TRACE = Path.home() / (
    "Library/Application Support/DoubaoWork/Default/.doubaowork/agent_mode/"
    "workspace/.sessions/38439351170988034/agents/m_0cwE7XHjtOc/system/trajectory.jsonl"
)


def load_user_turns(path: Path) -> list:
    """从 trajectory 里取用户原话，去掉系统注入与超长工具回填。"""
    out = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("role") != "user":
                continue
            c = o.get("content")
            if isinstance(c, list):
                c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
            if not isinstance(c, str):
                continue
            c = c.strip()
            if not c or _is_noise(c):
                continue
            out.append(c)
    return out


def _is_noise(s: str) -> bool:
    t = s.lstrip()
    if "<system-reminder>" in t[:80]:
        return True
    if "本轮选中的设备" in t:
        return True
    if t.startswith("# Writing and Layout") or t.startswith("=== TASK_FOCUS"):
        return True
    if len(t) > 1200:
        return True

    # 回显：trajectory 里有一批 role=user 但内容是助手输出或工具报错
    # （用户复制我的回复来追问、工具错误被回填成用户轮）。实测 120 条抽样里
    # 占 5~8 条。这些不表达意图，留着会让校准集的标签变脏。
    # 判据只看开头 60 字，避免误伤正文里提到这些词的真指令。
    head = t[:60]
    for k in ("汇总如下", "已完成。", "Traceback", "no credential",
              "让我先", "我来", "加载失败"):
        if k in head:
            return True
    return False


@dataclass
class Row:
    idx: int
    text: str
    markers: str
    kind: str
    target: str
    weak: bool = False

    def as_dict(self) -> dict:
        return {
            "i": self.idx,
            "text": self.text[:60],
            "markers": self.markers,
            "kind": self.kind,
            "target": self.target[:60],
            "weak": self.weak,
        }


def replay(texts: list, inferred: bool, semantic: bool = False) -> list:
    ctx = Context()
    rows = []
    for i, text in enumerate(texts):
        r = perceive_turn(text, ctx, semantic=semantic)
        if r.deixis:
            if r.resolved:
                top = r.resolved[0]
                rows.append(Row(i, text, ",".join(sorted(r.deixis)),
                                top["kind"], top["target"], bool(top.get("weak"))))
            else:
                rows.append(Row(i, text, ",".join(sorted(r.deixis)), "none", ""))
        feed(ctx, text)
        if inferred and r.deixis & (CONTINUE | SAME) and not r.resolved and ctx.turns:
            # 近似：用户说「继续」说明上一轮的事没完。真实系统里这个标志来自任务状态。
            ctx.turns[-1].done = False
    return rows


def summarize(rows: list, total: int) -> dict:
    with_deixis = len(rows)
    resolved = [r for r in rows if r.kind != "none"]
    strong = [r for r in resolved if not r.weak]
    kinds = {}
    for r in resolved:
        kinds[r.kind] = kinds.get(r.kind, 0) + 1
    short = [r for r in rows if len(r.text) <= 10]
    short_ok = [r for r in short if r.kind != "none"]
    return {
        "turns": total,
        "with_deixis": with_deixis,
        "resolved": len(resolved),
        "resolve_rate": round(len(resolved) / with_deixis, 4) if with_deixis else 0.0,
        "strong": len(strong),
        "strong_rate": round(len(strong) / with_deixis, 4) if with_deixis else 0.0,
        "by_kind": kinds,
        "short_total": len(short),
        "short_resolved": len(short_ok),
        "short_strong": sum(1 for r in short if r.kind != "none" and not r.weak),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default=str(DEFAULT_TRACE))
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    p = Path(args.path)
    if not p.exists():
        print(f"找不到轨迹：{p}")
        return 1

    texts = load_user_turns(p)
    print(f"真实用户轮次：{len(texts)}")
    print(f"≤8 字短指令：{sum(1 for t in texts if len(t) <= 8)}")

    out = {}
    for tag, inferred, semantic in (("bare", False, False),
                                    ("inferred", True, False),
                                    ("semantic", False, True)):
        rows = replay(texts, inferred, semantic)
        s = summarize(rows, len(texts))
        out[tag] = {"summary": s, "rows": [r.as_dict() for r in rows]}
        print(
            f"\n[{tag}] 带指代 {s['with_deixis']} 轮｜解出 {s['resolved']} "
            f"({s['resolve_rate']:.1%})，其中强 {s['strong']} ({s['strong_rate']:.1%})"
            f"｜短句 {s['short_total']} 解出 {s['short_resolved']} 强 {s['short_strong']}"
            f"｜分布 {s['by_kind']}"
        )

    print("\n--- bare / semantic 短句解指差异 ---")
    bare = {r["i"]: r for r in out["bare"]["rows"]}
    for r in out["semantic"]["rows"]:
        if len(r["text"]) > 10:
            continue
        b = bare.get(r["i"])
        if not b:
            continue
        if b["target"] != r["target"] or b["kind"] != r["kind"]:
            print(f"  {r['text']:<14} 字面[{b['kind']}] {b['target']}")
            print(f"  {'':<14} 语义[{r['kind']}] {r['target']}")

    print("\n--- bare 档：短句解指样本（前 30）---")
    for r in out["bare"]["rows"]:
        if len(r["text"]) <= 10:
            print(f"  [{r['kind']:<8}] {r['text']:<14} -> {r['target']}")

    print("\n--- inferred 档：bare 解不出但这里解出的（前 20）---")
    bare_none = {r["i"] for r in out["bare"]["rows"] if r["kind"] == "none"}
    shown = 0
    for r in out["inferred"]["rows"]:
        if r["i"] in bare_none and r["kind"] != "none" and shown < 20:
            print(f"  {r['text']:<14} -> [{r['kind']}] {r['target']}")
            shown += 1

    if args.json:
        dest = Path(args.json)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n明细已写：{dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())