"""影子观察层：真实写入时跑一次意图判定，只记建议，不执行覆写。

为什么先进影子而不是直接接管：覆写不可逆，而判据的标注集只有 18 条手工 case。
真实库上能证明的是「不误伤」（两两对撞 0 跨域误判），证明不了「该覆写时抓得住」——
后者需要真实写入流里出现过的样本。所以先让它在每次写入旁边跑一遍，把判定落到
jsonl，用真实分布决定能不能开闸。

作用域：只看同 anchor 的活跃证据。跨 anchor 的相似是平行知识，不是同一条规则的
新版本，拿它做覆写就是删别人的账。

默认关闭，LIQUID_INTENT_SHADOW=1 打开。任何异常都吞掉——影子绝不能阻塞真实写入。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

DEFAULT_LOG = "/Volumes/Fishbook/液环/liquidloop-state/intent_shadow.jsonl"


def enabled() -> bool:
    return os.environ.get("LIQUID_INTENT_SHADOW") == "1"


def observe(anchor_id: str, content: str, olds: list[tuple[str, str]],
            agent_id: str = "") -> dict | None:
    """跑一次判定并落盘。olds 必须是 [(evidence_id, content)]，且已限定同 anchor。

    返回落盘记录；关闭或出错时返回 None。
    """
    if not enabled() or not olds:
        return None
    try:
        from .analysis import Act, analyze
        from .cognition import Candidate

        frame = analyze(content, [Candidate(k, c) for k, c in olds])
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "anchor_id": anchor_id,
            "agent_id": agent_id,
            "act": frame.act.value,
            "score": round(float(frame.score), 4),
            "target": frame.target,
            "reason": frame.reason,
            "new_head": content[:120],
        }
        p = Path(os.environ.get("LIQUID_INTENT_SHADOW_LOG", DEFAULT_LOG))
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec
    except Exception:
        return None  # fail-open：影子观察不能影响真实写入


def stats(log: str | None = None) -> dict:
    """汇总影子日志的判定分布，用于决定是否开闸。"""
    p = Path(log or os.environ.get("LIQUID_INTENT_SHADOW_LOG", DEFAULT_LOG))
    if not p.is_file():
        return {"records": 0}
    acts: dict[str, int] = {}
    sup: list[dict] = []
    n = 0
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        n += 1
        acts[r.get("act", "?")] = acts.get(r.get("act", "?"), 0) + 1
        if r.get("act") == "supersede":
            sup.append(r)
    return {"records": n, "acts": acts, "supersede": len(sup), "samples": sup[-10:]}