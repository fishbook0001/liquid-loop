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

两套引擎分开记：analyze 是真实写入路径在用的（阈值 0.75），gate 是 shadow 观察用的
（阈值 0.85 + 作用域 + 结构差异）。两者失败模式不同，混成一个数字看不出谁退化了。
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


def _load_cases() -> list[dict]:
    return json.loads(CASES.read_text(encoding="utf-8"))["cases"]


# ── 失败根因分类（2026-12-15）──
#
# 为什么不是「policy / coverage」二分：跑起来才知道分数分布不支持二分。
# 18 case 里三个长期失败的分数是 0.609 / 0.796 / 0.828，跨了两个量级，
# 混成一个「覆盖不足」等于把三种病记成一种，曲线也就没有趋势可看。
#
# 分级依据全部来自代码里已有的常量，不另造阈值：
#   gate.SIM_FLOOR = 0.85   覆写判定线（gate.py 注释里记了「宁可漏判不可误删」的取舍）
#   0.75                     analyze 的门槛，代表「已有实质相似」
#
#   policy        过了 gate 线却判错 → 选错条目，是排序/策略问题
#   grey_zone     落在 0.75~0.85 → 阈值单侧取舍的必然代价。C4(0.8207) 与 C6(0.7961)
#                 是同一根线的两侧伤，调阈值只能让失败换个 case 出现，不减少总数。
#                 这一类增长不代表退化，动它之前必须先看另一侧。
#   embedding_gap 低于 0.75 → 嵌入没抓住语义（C7「报告」对「对外文书」）。
#                 这一类才是真缺陷，改判据或换嵌入才可能降下来。
#   blocked       分数为 0 → 被空内容/过短/跨域等非分数条件拦下。
GREY_FLOOR = 0.75


def _root_cause(score: float, gate_floor: float | None = None) -> str:
    if score <= 0.0:
        return "blocked"
    if gate_floor is not None and score >= gate_floor:
        return "policy"
    if score >= GREY_FLOOR:
        return "grey_zone"
    return "embedding_gap"


def _tally(fails: list[dict]) -> dict:
    out: dict[str, int] = {}
    for f in fails:
        out[f["root_cause"]] = out.get(f["root_cause"], 0) + 1
    return out


def _case_input(c: dict):
    """取出 (新内容, 候选列表[(key, content)])。dual/cross 类用 write_probe。"""
    if c.get("new_key"):
        new = next(e["content"] for e in c["entries"] if e["key"] == c["new_key"])
        cands = [(e["key"], e["content"]) for e in c["entries"] if e["key"] != c["new_key"]]
    else:
        new = c["write_probe"]["content"]
        cands = [(e["key"], e["content"]) for e in c["entries"]]
    return new, cands


def case_regression(matcher=None) -> dict:
    from liquid_loop.intent.analysis import Act, analyze
    from liquid_loop.intent.cognition import Candidate
    from liquid_loop.intent.gate import DEC_SUPERSEDE, SIM_FLOOR, gate
    from liquid_loop.intent.llm_matcher import build_matcher

    # 2026-12-15：bge 嵌入模型按用户要求下线，判定改由本地 Qwen 驱动。
    # 两者都不可用时直接抛错，不在没有判定能力的情况下跑出好看的假数字。
    matcher = matcher or build_matcher()
    engine = type(matcher).__name__

    cases = _load_cases()
    a_fail, g_fail = [], []
    for c in cases:
        new, cands = _case_input(c)
        truth = c["mode"] == "supersede"

        f = analyze(new, [Candidate(k, v) for k, v in cands], matcher=matcher)
        if (f.act is Act.SUPERSEDE) != truth:
            a_fail.append({"id": c["id"], "act": f.act.value,
                           "score": round(f.score, 3),
                           "root_cause": _root_cause(f.score)})

        g = gate(new, [v for _, v in cands], matcher=matcher)
        if (g.decision == DEC_SUPERSEDE) != truth:
            g_fail.append({"id": c["id"], "decision": g.decision,
                           "score": round(g.score, 3), "soft": g.soft,
                           "root_cause": _root_cause(g.score, gate_floor=SIM_FLOOR)})

    n = len(cases)
    return {
        "total": n,
        "engine": engine,
        "analyze": {"pass": n - len(a_fail), "fails": a_fail,
                    "by_cause": _tally(a_fail)},
        "gate": {"pass": n - len(g_fail), "fails": g_fail,
                 "by_cause": _tally(g_fail)},
    }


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


def live_collision(matcher=None) -> dict:
    """真实库两两对撞：测误覆写面，不是测准确率。

    18 case 只是手工标定的小样本。判据真正会不会丢数据，要看它架在真实库上
    判出多少「同一条规则」。跨 anchor 的判重尤其危险——不同主题的两条规则被
    判成同一条，等于静默删掉一条。第一版实测 260/903（28.79%）全部由出处前缀
    造成，剥离之后降到 0。这里把这条线钉住，以后改判据若把它拉回去会立刻露头。

    用 gate 而不是裸相似度：gate 自带作用域，跨锚直接返回 cross_scope 不计入覆写。
    cross_blocked 记录「有多少对是被作用域拦下来的」——如果这个数突然变大，
    说明库里出现了本该同锚却挂错锚的条目。

    2026-12-15：LLM matcher 下本项跳过。1378 对 × 0.7s ≈ 16 分钟，凌晨任务扛不住，
    而这一项测的是「误覆写面」，需要全量对撞才有意义，抽样会失真。
    跳过时显式写 skipped 字段，不让报告看起来像「0 判重 = 很干净」。
    """
    import itertools

    from liquid_loop.intent.gate import DEC_CROSS_SCOPE, DEC_SUPERSEDE, gate

    d = json.loads(STATE.read_text(encoding="utf-8"))
    alive = [e for e in d.get("evidences", [])
             if not e.get("superseded_by") and not e.get("invalidated_at")
             and len((e.get("content") or "").strip()) >= 40]

    pairs = len(alive) * (len(alive) - 1) // 2

    if matcher is not None and type(matcher).__name__ == "LlmMatcher":
        return {"rules": len(alive), "pairs": pairs, "hits": 0, "cross_blocked": 0,
                "rate_pct": None, "skipped": "llm_matcher_too_slow"}

    if len(alive) < 2:
        return {"rules": len(alive), "pairs": 0, "hits": 0, "cross_blocked": 0}

    hits = blocked = 0
    for x, y in itertools.combinations(alive, 2):
        r = gate(y["content"], [x["content"]], matcher=matcher,
                 anchor=y.get("anchor_id") or "", old_anchor=x.get("anchor_id") or "")
        if r.decision == DEC_SUPERSEDE:
            hits += 1
        elif r.decision == DEC_CROSS_SCOPE:
            blocked += 1
    return {"rules": len(alive), "pairs": pairs, "hits": hits,
            "cross_blocked": blocked,
            "rate_pct": round(hits / pairs * 100, 2) if pairs else 0.0}


def main():
    OUTDIR.mkdir(parents=True, exist_ok=True)
    LOGDIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now()

    from liquid_loop.intent.llm_matcher import build_matcher
    matcher = build_matcher()

    reg = case_regression(matcher)
    # 判定结果落盘：case 文本不变时，次日整轮 0 次推理，模型都不用加载
    if hasattr(matcher, "save_cache"):
        matcher.save_cache()
    lib = library_health()
    live = live_collision(matcher)
    report = {"ts": now.isoformat(timespec="seconds"), "engine": reg.get("engine"),
              "regression": reg, "library": lib, "live": live}
    if hasattr(matcher, "cache_stats"):
        report["matcher_cache"] = matcher.cache_stats()

    (OUTDIR / f"daily_{now:%Y%m%d}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUTDIR / "latest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    live_txt = ("对撞 跳过(" + live["skipped"] + ")" if live.get("skipped")
                else f"对撞 判重 {live['hits']}/{live['pairs']} 跨域拦下 {live['cross_blocked']}")
    line = (f"{now:%Y-%m-%d %H:%M} [{reg.get('engine', '?')}] "
            f"回归 analyze {reg['analyze']['pass']}/{reg['total']} "
            f"gate {reg['gate']['pass']}/{reg['total']} "
            f"| 活跃 {lib['alive']}/{lib['evidences']} 条 空壳 {lib['hollow']} "
            f"({lib['hollow_ratio']:.0%}) 覆写记录 {lib['superseded']} "
            f"| {live_txt}")
    with (LOGDIR / "intent_daily.log").open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line)
    for name in ("analyze", "gate"):
        if reg[name]["fails"]:
            print(f"{name} 回归失败：", json.dumps(reg[name]["fails"], ensure_ascii=False))

    # 根因汇总 + 曲线落盘。明细每天刷屏但没人看，曲线才看得出「哪一类在长」。
    causes = {n: reg[n]["by_cause"] for n in ("analyze", "gate") if reg[n]["by_cause"]}
    if causes:
        seg = " | ".join(
            f"{n}: " + " ".join(f"{k}×{v}" for k, v in sorted(c.items()))
            for n, c in causes.items())
        print(f"失败根因 {seg}")
        with (OUTDIR / "failure_curve.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"date": f"{now:%Y-%m-%d}", "detail": causes},
                                ensure_ascii=False) + "\n")

    if live["hits"]:
        print("实战待核验：判重 %d 对，需确认是「真重复」还是「判据偏松」" % live["hits"])


if __name__ == "__main__":
    main()