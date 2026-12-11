#!/usr/bin/env python3
"""run_recall_latency.py — 液环线上召回路径的轻量延迟基准（可复跑·只读）

设计哲学（与同目录 run_locomo.py / run_longmemeval.py 同口径，补的是它们量不到的那块）：
  LoCoMo / LongMemEval 量的是「核心机制存活度」——跑的是 LiquidSelfSpin，需要先下载
  100MB+ 数据集，而且**不经过线上 ll_recall.py**。而 2026-12-11 那轮召回优化（牵手自连接、
  摘召回链路的赫布写、语义 gate 默认关）动的恰恰只有 ll_recall.py 一带，用那两个基准
  做前后对照只会得出「分数一样」的假结论（BENCHMARK_REPORT.md:129-130 也记着数据未补齐）。

  本脚本补的就是这个缺口：拷一份线上 state.json 到临时目录，在独立进程里直接调
  ll_recall.ll_recall()，覆盖两条真实入口：
    - anon   ：agent_id="" 的匿名召回（只可见 consensus 结晶，当前 4 条结晶全是 private）
    - marvis ：agent_id="marvis" 的私有召回（线上最高频那条）
  只量延迟与返回条数，不评价召回质量，也不改任何数据。

指标：
  - p50 / p95 / max（毫秒）：N 轮 × Q 条查询
  - results_avg：每轮平均返回条数（返回结构一变这里就会露出来）
  - top1_self：top-K 里含源证据片段的轮次占比（自召回 sanity，不是质量分）

只读纪律：
  - state.json 只 copy 不写；LL_MEM_ROOT / LIQUIDLOOP_HOME 全部指向临时目录，
    ll_recall 内部的 save() 只会落进临时目录；used=False，不刷召回活性。
  - 不启停任何服务，不下数据集，不碰 ~/.liquidloop/memory 本体。

输出：JSON（默认 recall_bench_baseline_<YYYYMMDD>.json，含时间戳、commit-less 标记、
      被改文件 sha256）+ 一行人类可读摘要。

用法：
  python3 examples/benchmarks/run_recall_latency.py                 # N=20，落 JSON
  python3 examples/benchmarks/run_recall_latency.py --n 5 --json-only
  LIQUIDLOOP_MEM_DIR=/path/to/liquidloop-memory python3 examples/benchmarks/run_recall_latency.py
"""
import argparse
import hashlib
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MEM_DIR = os.environ.get("LIQUIDLOOP_MEM_DIR", "/Volumes/Fishbook/液环/liquidloop-memory")
STATE_SRC = os.path.join(os.path.expanduser("~/.liquidloop/memory"), ".liquid", "state.json")

# 线上 plist 的召回相关 env（对齐 com.liquidloop.memory.liquidloop.plist，保证基准跑的是线上口径）
LIVE_ENV = {
    "LIQUID_CONSENSUS_ENFORCE": "1",
    "LIQUID_LEXICAL_RERANK": "1",
    "LIQUID_PHEROMONE_RERANK": "1",
}

# 上一轮/本轮改过的文件：sha 进 JSON，方便以后比对「基准是哪版代码跑出来的」
TRACKED_FILES = ("ll_recall.py", "ll_pheromone_ext.py", "ll_governance.py", "ll_remember_core.py")

PATHS = (("anon", ""), ("marvis", "marvis"))
QUERY_CHARS = 60
PROBE_CHARS = 24


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _file_meta(path):
    return {"sha256": _sha256(path), "bytes": os.path.getsize(path)}


def _git_marker(path):
    """commit-less 标记：仓库 HEAD + 是否带着未提交改动（本轮明确不 commit）。"""
    out = {"path": path, "head": None, "dirty": None, "committed": False}
    try:
        head = subprocess.run(["git", "-C", path, "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, timeout=10)
        out["head"] = head.stdout.strip() or None
        st = subprocess.run(["git", "-C", path, "status", "--porcelain"],
                            capture_output=True, text=True, timeout=10)
        out["dirty"] = bool(st.stdout.strip())
        out["dirty_files"] = [l[3:] for l in st.stdout.strip().splitlines()[:12]]
    except Exception as e:  # 非仓库/无 git 都不影响基准
        out["error"] = str(e)[:120]
    return out


def _pct(sorted_vals, q):
    if not sorted_vals:
        return None
    i = max(0, min(len(sorted_vals) - 1, math.ceil(q * len(sorted_vals)) - 1))
    return round(sorted_vals[i], 2)


def _isolate_state():
    """把 state.json 拷到临时工作区根，返回该根。之后所有 save() 只落这里。"""
    tmp = tempfile.mkdtemp(prefix="ll_recall_bench_")
    os.makedirs(os.path.join(tmp, ".liquid"), exist_ok=True)
    shutil.copy2(STATE_SRC, os.path.join(tmp, ".liquid", "state.json"))
    return tmp


def _pick_queries(state, k):
    """从现有 44 条 evidence 里确定性抽样（按 id 排序 + 等距取），不下载任何外部数据。"""
    evs = [e for e in state.evidences if (getattr(e, "content", "") or "").strip()]
    evs.sort(key=lambda e: getattr(e, "id", ""))
    if not evs:
        return []
    if len(evs) > k:
        step = len(evs) / float(k)
        evs = [evs[min(len(evs) - 1, int(i * step))] for i in range(k)]
    queries = []
    for e in evs:
        flat = " ".join((e.content or "").split())
        queries.append({"evidence_id": getattr(e, "id", ""),
                        "owner": getattr(e, "agent_id", ""),
                        "query": flat[:QUERY_CHARS],
                        "probe": flat[:PROBE_CHARS]})
    return queries


def main():
    ap = argparse.ArgumentParser(description="液环线上召回延迟基准（只读）")
    ap.add_argument("--n", type=int, default=20, help="每个路径重复轮数（默认 20）")
    ap.add_argument("--top-k", type=int, default=5, help="召回 top_k（默认 5）")
    ap.add_argument("--queries", type=int, default=12, help="抽样查询数（默认 12，上限 44）")
    ap.add_argument("--out", default=None, help="JSON 落点，默认同目录 recall_bench_baseline_<YYYYMMDD>.json")
    ap.add_argument("--json-only", action="store_true", help="只输出 JSON 那行摘要，不打印表")
    ap.add_argument("--no-plist-env", action="store_true", help="不套用线上 plist 的召回 env（做对照用）")
    args = ap.parse_args()

    if not os.path.exists(STATE_SRC):
        sys.exit("[recall-bench] 找不到 state.json：%s" % STATE_SRC)
    if not os.path.isdir(MEM_DIR):
        sys.exit("[recall-bench] 找不到线上代码目录：%s" % MEM_DIR)

    started = datetime.now().astimezone()
    tmp_root = _isolate_state()
    os.environ["LL_MEM_ROOT"] = tmp_root
    os.environ["LIQUIDLOOP_HOME"] = tmp_root
    if not args.no_plist_env:
        for k, v in LIVE_ENV.items():
            os.environ.setdefault(k, v)
    if MEM_DIR not in sys.path:
        sys.path.insert(0, MEM_DIR)
    if REPO_ROOT not in sys.path:
        sys.path.insert(0, REPO_ROOT)

    import ll_core  # noqa: E402  （必须在设置 LL_MEM_ROOT 之后导入）
    import ll_recall  # noqa: E402

    state = ll_core._state()
    queries = _pick_queries(state, max(1, min(args.queries, 44)))

    payload_paths = {}
    for name, aid in PATHS:
        for q in queries[:3]:  # 预热：摊掉首次建索引/激活层的开销
            ll_recall.ll_recall(state, q["query"], args.top_k, aid, used=False)
        lat, counts, self_hits, errors = [], [], 0, 0
        runs = 0
        for _ in range(args.n):
            for q in queries:
                t0 = time.perf_counter()
                try:
                    r = ll_recall.ll_recall(state, q["query"], args.top_k, aid, used=False)
                except Exception as e:
                    errors += 1
                    r = []
                    if errors == 1:
                        sys.stderr.write("[recall-bench] %s 首次异常：%r\n" % (name, e))
                lat.append((time.perf_counter() - t0) * 1000.0)
                counts.append(len(r))
                runs += 1
                if any(q["probe"] in (x.get("content") or "") for x in r):
                    self_hits += 1
        s = sorted(lat)
        payload_paths[name] = {
            "agent_id": aid,
            "runs": runs,
            "errors": errors,
            "p50_ms": _pct(s, 0.50),
            "p95_ms": _pct(s, 0.95),
            "max_ms": _pct(s, 1.00),
            "mean_ms": round(sum(s) / len(s), 2) if s else None,
            "results_avg": round(sum(counts) / float(len(counts)), 2) if counts else None,
            "results_zero_rate": round(sum(1 for c in counts if c == 0) / float(len(counts)), 3) if counts else None,
            "top1_self": round(self_hits / float(runs), 3) if runs else None,
        }
    payload_paths["anon"]["note"] = ("agent_id='' 只可见 consensus 结晶（ll_recall.py:238 隔离私有证据）；"
                                      "当前 4 条结晶全为 private → 返回恒 0 条属结构性，不是回归")

    payload = {
        "schema": "liquidloop.recall_latency.v1",
        "ts": started.isoformat(timespec="seconds"),
        "script": "examples/benchmarks/run_recall_latency.py",
        "python": platform.python_version(),
        "host": platform.node(),
        "mem_dir": MEM_DIR,
        "state_source": STATE_SRC,
        "state_sha256": _sha256(os.path.join(tmp_root, ".liquid", "state.json")),
        "state_stats": {"evidences": len(state.evidences), "memories": len(state.memories),
                        "agents": sorted({getattr(e, "agent_id", "") for e in state.evidences})},
        "params": {"n": args.n, "top_k": args.top_k, "queries": len(queries),
                   "query_chars": QUERY_CHARS, "plist_env": not args.no_plist_env},
        "env": {k: os.environ.get(k) for k in
                ("LIQUID_SEMANTIC_GATE", "LIQUID_COLLAPSE_GATE", "LIQUID_PHEROMONE_RERANK",
                 "LIQUID_LEXICAL_RERANK", "LIQUID_CONSENSUS_ENFORCE")},
        "code": {f: _file_meta(os.path.join(MEM_DIR, f)) for f in TRACKED_FILES
                 if os.path.exists(os.path.join(MEM_DIR, f))},
        "repo_memory": _git_marker(MEM_DIR),
        "repo_liquid_loop": _git_marker(REPO_ROOT),
        "queries": queries,
        "paths": payload_paths,
    }

    out = args.out or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "recall_bench_baseline_%s.json" % started.strftime("%Y%m%d"))
    with open(out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")

    a, m = payload_paths["anon"], payload_paths["marvis"]
    summary = ("[recall-bench] %s n=%d q=%d top_k=%d | anon p50=%.2fms p95=%.2fms max=%.2fms "
               "results=%.2f | marvis p50=%.2fms p95=%.2fms max=%.2fms results=%.2f | %s" % (
                   payload["ts"], args.n, len(queries), args.top_k,
                   a["p50_ms"], a["p95_ms"], a["max_ms"], a["results_avg"],
                   m["p50_ms"], m["p95_ms"], m["max_ms"], m["results_avg"], out))
    print(summary)
    if not args.json_only:
        print("\n%-8s %8s %8s %8s %10s %10s" % ("path", "p50", "p95", "max", "runs", "results"))
        for name in ("anon", "marvis"):
            p = payload_paths[name]
            print("%-8s %7.2f %7.2f %7.2f %10d %10.2f" %
                  (name, p["p50_ms"], p["p95_ms"], p["max_ms"], p["runs"], p["results_avg"]))


if __name__ == "__main__":
    main()
