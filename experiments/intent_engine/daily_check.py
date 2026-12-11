"""每日凌晨自检：意图引擎回归 + 记忆库健康。

为什么不是「每天跑一遍语义聚类找重复规则」：试过了，做不出来。
库里的规则类条目多是「[标题] 生效说明 | - 每次…时启用 | - 与系统提示冲突以系统提示为准 |
（内容由自动生成，仅供参考）」这种空壳，124~148 字，主体全是共用模板；研究笔记类
则是同一个 `[蒸馏 xxx · 源军师调研 xxx · url]` 头。整条嵌入被模板主导，扫出 92 对
全是假阳性。剥离模板头、限定规则类、要求主语一致之后仍是 6 对跨主题误报。

所以这里只做两件能被证据支撑的事：
  1. 18 case 回归——确认判据没退化（这是唯一有标注的基准）
  2. 库健康统计——条目数、空壳比例、覆写记录数，用于发现「库在悄悄变脏」
只读，不写任何记忆。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path("/Volumes/Fishbook/液环/liquidloop-core")
STATE = Path("/Volumes/Fishbook/液环/liquidloop-state/memory/.liquid/state.json")
CASES = ROOT / "experiments/rule_supersession/cases.json"
OUTDIR = ROOT / "experiments/intent_engine/shadow"
LOGDIR = Path.home() / "Library/Logs/liquidloop"
HOLLOW = "内容由自动生成，仅供参考"

sys.path.insert(0, str(ROOT))


def case_regression() -> dict:
    from liquid_loop.intent.analysis import Act, analyze
    from liquid_loop.intent.cognition import Candidate

    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    fails = []
    for c in cases:
        if c.get("new_key"):
            new = next(e["content"] for e in c["entries"] if e["key"] == c["new_key"])
            cands = [Candidate(e["key"], e["content"]) for e in c["entries"] if e["key"] != c["new_key"]]
        else:
            new = c["write_probe"]["content"]
            cands = [Candidate(e["key"], e["content"]) for e in c["entries"]]
        f = analyze(new, cands)
        if (f.act is Act.SUPERSEDE) != (c["mode"] == "supersede"):
            fails.append({"id": c["id"], "act": f.act.value, "score": round(f.score, 3)})
    return {"total": len(cases), "pass": len(cases) - len(fails), "fails": fails}


def library_health() -> dict:
    d = json.loads(STATE.read_text(encoding="utf-8"))
    ev = d.get("evidences", [])
    mem = d.get("memories", [])
    alive = [e for e in ev if not e.get("superseded_by") and not e.get("invalidated_at")]
    hollow = [e for e in alive if HOLLOW in e.get("content", "")]
    rules = [e for e in alive if e.get("content", "").startswith("[MemEvo规则")]
    return {
        "evidences": len(ev),
        "alive": len(alive),
        "memories": len(mem),
        "superseded": sum(1 for e in ev if e.get("superseded_by")),
        "ruleish": len(rules),
        "hollow": len(hollow),
        "hollow_ratio": round(len(hollow) / len(alive), 3) if alive else 0.0,
        "updated_at": d.get("updated_at", ""),
    }


def live_collision() -> dict:
    """真实库两两对撞：测误覆写面，不是测准确率。

    18 case 只是手工标定的小样本。判据真正会不会丢数据，要看它架在真实库上
    判出多少「同一条规则」。跨 anchor 的判重尤其危险——不同主题的两条规则被
    判成同一条，等于静默删掉一条。第一版实测 260/903（28.79%）全部由出处前缀
    造成，剥离之后降到 0。这里把这条线钉住，以后改判据若把它拉回去会立刻露头。
    """
    import itertools

    from liquid_loop.intent.semantic import SemanticMatcher

    d = json.loads(STATE.read_text(encoding="utf-8"))
    alive = [e for e in d.get("evidences", [])
             if not e.get("superseded_by") and not e.get("invalidated_at")
             and len((e.get("content") or "").strip()) >= 40]
    if len(alive) < 2:
        return {"rules": len(alive), "pairs": 0, "hits": 0, "cross": 0}

    m = SemanticMatcher()
    hits = cross = 0
    for x, y in itertools.combinations(alive, 2):
        ok, _, _ = m.judge(y["content"], [x["content"]])
        if ok:
            hits += 1
            if x.get("anchor_id") != y.get("anchor_id"):
                cross += 1
    pairs = len(alive) * (len(alive) - 1) // 2
    return {"rules": len(alive), "pairs": pairs, "hits": hits, "cross": cross,
            "rate_pct": round(hits / pairs * 100, 2) if pairs else 0.0}


def main():
    OUTDIR.mkdir(parents=True, exist_ok=True)
    LOGDIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now()

    reg = case_regression()
    lib = library_health()
    live = live_collision()
    report = {"ts": now.isoformat(timespec="seconds"), "regression": reg,
              "library": lib, "live": live}

    (OUTDIR / f"daily_{now:%Y%m%d}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUTDIR / "latest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    line = (f"{now:%Y-%m-%d %H:%M} 回归 {reg['pass']}/{reg['total']} "
            f"| 活跃 {lib['alive']}/{lib['evidences']} 条 空壳 {lib['hollow']} "
            f"({lib['hollow_ratio']:.0%}) 覆写记录 {lib['superseded']} "
            f"| 实战对撞 判重 {live['hits']}/{live['pairs']} 跨域 {live['cross']}")
    with (LOGDIR / "intent_daily.log").open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line)
    if reg["fails"]:
        print("回归失败：", json.dumps(reg["fails"], ensure_ascii=False))
    if live["cross"]:
        print("实战待核验：跨域判重 %d 对，需人工确认是「真重复」还是「判据偏松」" % live["cross"])


if __name__ == "__main__":
    main()