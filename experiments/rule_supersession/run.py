#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rule_supersession 探针（2026-12-11）

目的：旧规范被新变更覆盖时，液环召回是否「只给最新版」、会不会「新旧双返」。
只读纪律：全部在 tempfile 临时根下跑（LL_MEM_ROOT=tmp），不读不写 ~/.liquidloop/memory。
信息素网络路径已改指 tmp，线上 pheromone_state.json 一字不动。
唯一外溢写：advisory_log.jsonl（硬编码路径），跑前记行数、跑后由外层截回。

用法：/opt/homebrew/bin/python3.14 run.py
"""
import copy
import hashlib
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parent
CORE_DIR = EXP_DIR.parent.parent
MEM_DIR = Path(os.environ.get("LIQUIDLOOP_MEM_DIR", "/Volumes/Fishbook/液环/liquidloop-memory"))
OUT_DIR = EXP_DIR / "out"
ADVISORY = Path.home() / "liquid-loop" / "experiments" / "advisory_log.jsonl"
PHE_REAL = Path.home() / "liquid-loop" / "experiments" / "pheromone_state.json"

TMP = Path(tempfile.mkdtemp(prefix="ll_rule_supersede_"))
(TMP / ".liquid").mkdir(parents=True, exist_ok=True)
os.environ["LL_MEM_ROOT"] = str(TMP)
for _k in ("LIQUID_LEXICAL_RERANK", "LIQUID_PHEROMONE_RERANK", "LIQUID_RAW_RAG"):
    os.environ.pop(_k, None)
sys.path.insert(0, str(CORE_DIR))
sys.path.insert(0, str(MEM_DIR))

_TRUST = {"agents": {a: {"trust_level": 2, "revoked": False, "used": 0,
                        "date": datetime.now().strftime("%Y-%m-%d"), "daily_limit": 5000}
                    for a in ("probe_a", "probe_b")}}
(TMP / "trust.json").write_text(json.dumps(_TRUST, ensure_ascii=False), encoding="utf-8")

from liquid_loop.workspace_state import WorkspaceState
from liquid_loop.workspace_models import Anchor, Evidence
from liquid_loop.storage import save as st_save, load as st_load
from ll_recall import ll_recall
from ll_remember import ll_remember
from ll_governance import ll_feedback
import ll_pheromone_ext

ll_pheromone_ext._STATE_PATH = str(TMP / "pheromone_state.json")

VARIANTS = [
    {"id": "V1_online", "rar": False, "phe": "1", "lex": "1", "k": 5},
    {"id": "V2_rar", "rar": True, "phe": "1", "lex": "1", "k": 5},
    {"id": "V1_online_k3", "rar": False, "phe": "1", "lex": "1", "k": 3},
    {"id": "V2_rar_k3", "rar": True, "phe": "1", "lex": "1", "k": 3},
    {"id": "A0_pure", "rar": False, "phe": "0", "lex": "0", "k": 5},
    {"id": "A1_phe", "rar": False, "phe": "1", "lex": "0", "k": 5},
    {"id": "A2_lex", "rar": False, "phe": "0", "lex": "1", "k": 5},
]
MAIN = ("V1_online", "V2_rar")
CONTROL_MODES = ("dual", "cross_agent")


def fpid(content):
    return hashlib.sha256("".join((content or "").split()).lower().encode("utf-8")).hexdigest()[:12]


def _anchor(s, name, created):
    a = Anchor(id="anc_" + fpid(name)[:8], name=name,
               description="rule_supersession probe anchor", created_at=created)
    s.anchors.append(a)
    return a


def build_state(case):
    s = WorkspaceState()
    base = datetime.now(timezone.utc)
    a = _anchor(s, case.get("anchor", "probe_rule"), base.isoformat())
    for ent in case["entries"]:
        e = Evidence(id=ent["key"], anchor_id=a.id, content=ent["content"],
                     timestamp=(base - timedelta(days=ent.get("days_old", 0))).isoformat(),
                     agent_id=ent.get("agent", "probe_a"),
                     confidence=float(ent.get("confidence", 0.9)))
        if ent.get("valid_from"):
            e.valid_from = ent["valid_from"]
        s.evidences.append(e)
        a.evidence_ids.append(e.id)
    return s


def build_c12(case, with_new=True):
    s = WorkspaceState()
    base = datetime.now(timezone.utc)
    _anchor(s, "probe_rule", base.isoformat())
    old = case["entries"][0]["content"]
    new = case["entries"][1]["content"]
    for _ in range(2):
        s.add_evidence("probe_rule", old, agent_id="probe_a", confidence=0.9)
    if with_new:
        s.add_evidence("probe_rule", new, agent_id="probe_a", confidence=0.9)
    back = (base - timedelta(days=90)).isoformat()
    for e in s.evidences:
        if e.content == old:
            e.timestamp = back
    for m in s.memories:
        m.formed_at = back
    return s


def fp2key_map(case):
    m = {}
    for ent in case["entries"]:
        m.setdefault(fpid(ent["content"]), ent["key"])
    return m


def apply_variant(v):
    if v["phe"] == "1":
        os.environ["LIQUID_PHEROMONE_RERANK"] = "1"
    else:
        os.environ.pop("LIQUID_PHEROMONE_RERANK", None)
    if v["lex"] == "1":
        os.environ["LIQUID_LEXICAL_RERANK"] = "1"
    else:
        os.environ.pop("LIQUID_LEXICAL_RERANK", None)
    os.environ.pop("LIQUID_RAW_RAG", None)


def run_one(base_state, q, agent_id, v):
    apply_variant(v)
    st = copy.deepcopy(base_state)
    t0 = time.time()
    err = ""
    try:
        res = ll_recall(st, q, top_k=v["k"], agent_id=agent_id, rar=v["rar"], used=False)
    except Exception as ex:
        res, err = [], "%s: %s" % (type(ex).__name__, ex)
    return res, err, round((time.time() - t0) * 1000, 1)


def to_keys(res, mp):
    keys, ranks, scores, phe, types = [], {}, {}, [], {}
    for i, r in enumerate(res):
        k = mp.get(fpid(r.get("content", ""))) or ("?" + fpid(r.get("content", ""))[:6])
        keys.append(k)
        ranks.setdefault(k, i + 1)
        scores[k] = r.get("score")
        types[k] = r.get("type", "")
        if r.get("pheromone"):
            phe.append(k)
    return keys, ranks, scores, phe, types

def evaluate(cases):
    rows = []
    for case in cases["cases"]:
        base = build_c12(case) if case.get("crystallize") else build_state(case)
        mp = fp2key_map(case)
        new = case.get("new_key") or ""
        old_keys = case.get("old_keys") or []
        mid_keys = case.get("mid_keys") or []
        for qd in case["queries"]:
            agent = qd.get("agent", "probe_a")
            for v in VARIANTS:
                res, err, ms = run_one(base, qd["q"], agent, v)
                keys, ranks, scores, phe, types = to_keys(res, mp)
                rec = {
                    "case": case["id"], "form": case["form"], "mode": case["mode"],
                    "q": qd["q"], "kind": qd["kind"], "variant": v["id"], "k": v["k"],
                    "rar": v["rar"], "phe": v["phe"], "lex": v["lex"], "agent": agent,
                    "keys": keys, "ranks": ranks, "scores": scores, "types": types,
                    "phe_flagged": phe, "ms": ms, "err": err, "anon": False,
                    "new_in": (new in ranks), "old_in": any(k in ranks for k in old_keys),
                    "top1_is_new": bool(new) and bool(keys) and keys[0] == new,
                    "top1_key": keys[0] if keys else "",
                    "must_ok": all(k in ranks for k in qd["must"]),
                    "must_not_ok": all(k not in ranks for k in qd["must_not"]),
                    "miss": [k for k in qd["must"] if k not in ranks],
                    "mid_in": [k for k in mid_keys if k in ranks],
                }
                rec["pass"] = rec["must_ok"] and rec["must_not_ok"]
                rows.append(rec)
            for v in VARIANTS[:2]:
                res, err, ms = run_one(base, qd["q"], "", v)
                ev = [r for r in res if r.get("type") != "memory"]
                rows.append({
                    "case": case["id"], "form": case["form"], "mode": case["mode"],
                    "q": qd["q"], "kind": qd["kind"], "variant": v["id"], "k": v["k"],
                    "agent": "", "anon": True, "evidence_count": len(ev), "total": len(res),
                    "err": err, "ms": ms,
                })
    return rows


def _frac(a, b):
    return {"num": a, "den": b, "pct": (round(100.0 * a / b, 1) if b else None)}


def compute_metrics(rows):
    out = {}
    groups = {"V1_online": ("V1_online",), "V2_rar": ("V2_rar",), "both_main": MAIN}
    for gname, vid in groups.items():
        sup = [r for r in rows if not r.get("anon") and r["mode"] == "supersede"
               and r["variant"] in vid and r["k"] == 5]
        vid3 = tuple(v + "_k3" for v in vid)
        sup3 = [r for r in rows if not r.get("anon") and r["mode"] == "supersede"
                and r["variant"] in vid3 and r["k"] == 3]
        ctl = [r for r in rows if not r.get("anon") and r["mode"] in CONTROL_MODES
               and r["variant"] in vid and r["k"] == 5]
        ctl3 = [r for r in rows if not r.get("anon") and r["mode"] in CONTROL_MODES
                and r["variant"] in vid3 and r["k"] == 3]
        by_kind = {}
        for kind in ("old_wording", "new_wording", "neutral", "domain_a", "domain_b", "dual",
                     "agent_a", "agent_b"):
            sub = [r for r in sup if r["kind"] == kind]
            if sub:
                by_kind[kind] = {"n": len(sub),
                                 "top1_new": sum(1 for r in sub if r["top1_is_new"]),
                                 "pass": sum(1 for r in sub if r["pass"])}
        out[gname] = {
            "k5": {
                "supersede_n": len(sup),
                "correct": _frac(sum(1 for r in sup if r["pass"]), len(sup)),
                "dual_return": _frac(sum(1 for r in sup if r["new_in"] and r["old_in"]), len(sup)),
                "new_missing": _frac(sum(1 for r in sup if not r["new_in"]), len(sup)),
                "top1_new": _frac(sum(1 for r in sup if r["top1_is_new"]), len(sup)),
                "mid_version_leak_C5": _frac(sum(1 for r in sup if r["mid_in"]),
                                             sum(1 for r in sup if r["case"] == "C5")),
                "control_n": len(ctl),
                "false_supersede": _frac(sum(1 for r in ctl if not r["must_ok"]), len(ctl)),
                "control_miss_detail": [{"case": r["case"], "kind": r["kind"], "miss": r["miss"],
                                         "keys": r["keys"]} for r in ctl if not r["must_ok"]],
            },
            "k3": {
                "supersede_n": len(sup3),
                "correct": _frac(sum(1 for r in sup3 if r["pass"]), len(sup3)),
                "dual_return": _frac(sum(1 for r in sup3 if r["new_in"] and r["old_in"]), len(sup3)),
                "top1_new": _frac(sum(1 for r in sup3 if r["top1_is_new"]), len(sup3)),
                "control_n": len(ctl3),
                "false_supersede": _frac(sum(1 for r in ctl3 if not r["must_ok"]), len(ctl3)),
            },
            "by_kind": by_kind,
        }
    return out


def ablation(rows):
    out = {}
    for vid in ("A0_pure", "A1_phe", "A2_lex", "V1_online"):
        sub = [r for r in rows if not r.get("anon") and r["variant"] == vid
               and r["k"] == 5 and r["kind"] == "old_wording" and r["mode"] == "supersede"]
        out[vid] = {"n": len(sub),
                    "top1_new": sum(1 for r in sub if r["top1_is_new"]),
                    "pass": sum(1 for r in sub if r["pass"]),
                    "phe_leaks": sum(len(r.get("phe_flagged") or []) for r in sub),
                    "phe_leak_keys": [k for r in sub for k in (r.get("phe_flagged") or [])]}
    return out

def write_side(cases):
    os.environ["LIQUID_WRITE_HEAL"] = "1"
    rows = []
    for case in cases["cases"]:
        wp = case["write_probe"]
        if case.get("crystallize"):
            st = build_c12(case, with_new=False)
        else:
            trimmed = dict(case)
            trimmed["entries"] = [e for e in case["entries"] if e["key"] != (case.get("new_key") or "")]
            st = build_state(trimmed)
        try:
            r = ll_remember(st, wp["content"], "probe_rule", agent_id=wp["agent"], confidence=0.9)
        except Exception as ex:
            rows.append({"case": case["id"], "mode": case["mode"],
                         "error": "%s: %s" % (type(ex).__name__, ex), "verdict": "error"})
            continue
        sug = r.get("supersede_suggestion") or {}
        loser = sug.get("loser_id", "")
        old_fps = {fpid(e["content"]) for e in case["entries"] if e["key"] in set(case.get("old_keys") or [])}
        loser_fp = next((fpid(e.content) for e in st.evidences if e.id == loser), None)
        if case["mode"] == "supersede":
            verdict = "correct" if (loser and loser_fp in old_fps) else ("missed" if not loser else "wrong")
        else:
            verdict = "wrong" if loser else "none"
        rows.append({"case": case["id"], "mode": case["mode"], "ok": r.get("ok"),
                     "decision": r.get("decision"), "duplicate": r.get("duplicate"),
                     "loser": loser, "reason": sug.get("reason", ""),
                     "similarity": sug.get("similarity"), "stale_days": sug.get("stale_days"),
                     "verdict": verdict, "state_evidence_ids": [e.id for e in st.evidences]})
    os.environ.pop("LIQUID_WRITE_HEAL", None)
    return rows


def test_persist(cases):
    case = next(c for c in cases["cases"] if c["id"] == "C12")
    s = build_c12(case)
    if not s.memories:
        return {"ok": False, "error": "no memory nucleated"}
    mem = s.memories[0]
    fb = ll_feedback(s, {"memory_id": mem.id, "signal": "fail", "agent_id": "probe_a"})
    before = getattr(mem, "invalidated_at", None)
    root = TMP / "persist"
    (root / ".liquid").mkdir(parents=True, exist_ok=True)
    st_save(s, root)
    files = sorted(p.name for p in (root / ".liquid").glob("*"))
    raw = {}
    for name in files:
        if name.endswith(".json"):
            try:
                cand = json.loads((root / ".liquid" / name).read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(cand, dict) and cand.get("memories"):
                raw = cand
                break
    memraw = next((m for m in raw.get("memories", []) if m.get("id") == mem.id), None)
    s2 = st_load(root)
    after_obj = next((m for m in s2.memories if m.id == mem.id), None)
    return {"memory_id": mem.id, "feedback_ok": fb.get("ok"), "feedback_action": fb.get("action"),
            "attr_before_save": before, "state_files": files,
            "memory_json_keys": sorted(memraw.keys()) if memraw else None,
            "invalidated_at_in_json": (memraw or {}).get("invalidated_at"),
            "after_reload": getattr(after_obj, "invalidated_at", "MISSING_ATTR"),
            "reload_memory_count": len(s2.memories)}


def test_cryst(cases):
    case = next(c for c in cases["cases"] if c["id"] == "C12")
    res = []
    for i in range(3):
        s = build_c12(case, with_new=False)
        res.append({"trial": i + 1, "evidences": len(s.evidences), "memories": len(s.memories),
                    "scopes": [getattr(m, "scope", "") for m in s.memories],
                    "contributors": [list(getattr(m, "contributors", [])) for m in s.memories]})
    return res

def table_rows(cases, rows):
    out = []
    for case in cases["cases"]:
        sub = [r for r in rows if not r.get("anon") and r["case"] == case["id"]
               and r["variant"] in MAIN and r["k"] == 5]
        n = len(sub)
        dual = sum(1 for r in sub if r.get("new_in") and r.get("old_in"))
        top1 = sum(1 for r in sub if r.get("top1_is_new"))
        passed = sum(1 for r in sub if r.get("pass"))
        top1_keys = []
        for r in sub:
            if r["top1_key"] and r["top1_key"] not in top1_keys:
                top1_keys.append(r["top1_key"])
        out.append({"case": case["id"], "form": case["form"], "mode": case["mode"],
                    "triples": n, "pass": passed, "dual": dual, "top1_new": top1,
                    "top1_keys": top1_keys, "verdict": "PASS" if passed == n else "FAIL",
                    "miss": sorted({m for r in sub for m in (r.get("miss") or [])}),
                    "mid_in": sorted({m for r in sub for m in (r.get("mid_in") or [])}),
                    "detail": [{"q": r["q"], "kind": r["kind"], "variant": r["variant"],
                                "keys": r["keys"], "scores": r["scores"], "pass": r["pass"],
                                "err": r["err"]} for r in sub]})
    return out


def main():
    t0 = time.time()
    adv_before = len(ADVISORY.read_text(encoding="utf-8").splitlines()) if ADVISORY.exists() else 0
    phe_sha_before = hashlib.sha256(PHE_REAL.read_bytes()).hexdigest() if PHE_REAL.exists() else ""
    cases = json.loads((EXP_DIR / "cases.json").read_text(encoding="utf-8"))
    rows = evaluate(cases)
    metrics = compute_metrics(rows)
    abl = ablation(rows)
    ws = write_side(cases)
    persist = test_persist(cases)
    cryst = test_cryst(cases)
    table = table_rows(cases, rows)
    adv_after = len(ADVISORY.read_text(encoding="utf-8").splitlines()) if ADVISORY.exists() else 0
    phe_sha_after = hashlib.sha256(PHE_REAL.read_bytes()).hexdigest() if PHE_REAL.exists() else ""
    anon = [r for r in rows if r.get("anon")]
    result = {
        "meta": {"ts": datetime.now().isoformat(timespec="seconds"),
                 "python": sys.version.split()[0], "core_dir": str(CORE_DIR),
                 "mem_dir": str(MEM_DIR), "mem_dir_realpath": os.path.realpath(str(MEM_DIR)),
                 "tmp_root": str(TMP), "elapsed_s": round(time.time() - t0, 1),
                 "rows": len(rows), "advisory_before": adv_before, "advisory_after": adv_after,
                 "phe_sha_before": phe_sha_before, "phe_sha_after": phe_sha_after,
                 "phe_path_used": ll_pheromone_ext._STATE_PATH},
        "metrics": metrics, "ablation": abl,
        "anon_assert": {"rows": len(anon),
                        "evidence_leak": sum(1 for r in anon if r.get("evidence_count", 0) > 0),
                        "detail": [{"case": r["case"], "variant": r["variant"], "total": r["total"],
                                    "evidence_count": r["evidence_count"], "err": r["err"]} for r in anon]},
        "write_side": {"rows": ws,
                       "emitted": sum(1 for r in ws if r.get("loser")),
                       "wrong": sum(1 for r in ws if r.get("verdict") == "wrong"),
                       "correct": sum(1 for r in ws if r.get("verdict") == "correct"),
                       "missed": sum(1 for r in ws if r.get("verdict") == "missed"),
                       "errors": [r for r in ws if r.get("error")]},
        "persist": persist, "crystallize_stability": cryst,
        "table": table, "detail_rows": rows}
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fp = OUT_DIR / ("results_%s.json" % ts)
    fp.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print("OUT", fp)
    print("TMP", TMP)
    print("ADVISORY %s -> %s ; PHE sha same: %s" % (adv_before, adv_after, phe_sha_before == phe_sha_after))
    for g in ("V1_online", "V2_rar", "both_main"):
        m = metrics[g]
        print("[%s] k5 pass %s | dual %s | top1 %s | new_missing %s | ctl false_super %s" % (
            g, m["k5"]["correct"], m["k5"]["dual_return"], m["k5"]["top1_new"],
            m["k5"]["new_missing"], m["k5"]["false_supersede"]))
        print("      k3 pass %s | dual %s | top1 %s" % (
            m["k3"]["correct"], m["k3"]["dual_return"], m["k3"]["top1_new"]))
        print("      by_kind %s" % json.dumps(m["by_kind"], ensure_ascii=False))
    print("ABLATION", json.dumps(abl, ensure_ascii=False))
    print("CTL MISS", json.dumps(metrics["both_main"]["k5"]["control_miss_detail"], ensure_ascii=False))
    print("WRITE_SIDE", json.dumps({k: v for k, v in result["write_side"].items() if k not in ("rows", "errors")},
                                  ensure_ascii=False))
    for r in ws:
        print("   ws", r.get("case"), r.get("verdict"), r.get("reason"), r.get("loser"),
              r.get("stale_days"), r.get("similarity"), r.get("error", ""))
    print("PERSIST", json.dumps(persist, ensure_ascii=False))
    print("CRYST", json.dumps(cryst, ensure_ascii=False))
    print("ANON leak", result["anon_assert"]["evidence_leak"], "/", result["anon_assert"]["rows"])
    print("TABLE")
    for t in table:
        print("  %-4s %-24s %-12s tri=%-2d pass=%-2d dual=%-2d top1=%-2d top1keys=%s %s miss=%s mid=%s" % (
            t["case"], t["form"], t["mode"], t["triples"], t["pass"], t["dual"], t["top1_new"],
            t["top1_keys"], t["verdict"], t["miss"], t["mid_in"]))


if __name__ == "__main__":
    main()
