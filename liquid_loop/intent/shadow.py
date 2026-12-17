"""影子观察层：真实写入时旁跑一次意图判定，只记建议，不执行覆写。

## 输入 / 输出槽位
- 输入：新文本、候选证据列表、可选 anchor；记录追加到 ``intent_shadow.jsonl``。
- 输出：覆写建议与 log_id；不修改真实记忆，不返回覆写指令；outcome 由外部观察回填。

## 现行判定条件
- 作用域：只看同 anchor 的活跃证据；跨 anchor 的相似是平行知识，不作为同条规则新版本。
- fail-open：任何异常吞掉降级，影子不阻塞真实写入。
- 开关：默认开启，``LIQUID_INTENT_SHADOW=0`` 关闭；判据为字面骨架 Dice，无模型加载、无向量编码。

## 历史与边界依据
- 覆写不可逆，而标注集只有 18 条手工 case；真实库能证明「不误伤」（两两对撞 0 跨域误判），
  证明不了「该覆写时抓得住」，后者需要真实写入流样本。先在写入流旁跑记录，用真实分布决定能否开闸接管。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

DEFAULT_LOG = "/Volumes/Fishbook/液环/liquidloop-state/intent_shadow.jsonl"

# 判定溯源闭环：每条判定先给自己一个可回填的 log_id，之后由外部观察补 outcome。
# 为什么必须闭环：影子日志现在只有「判了什么」，没有「判得对不对」。
# 没有 outcome 的日志只能做分布统计，做不了阈值校准——阈值仍然只能靠手写 case 调。
OUT_CONFIRMED = "confirmed"   # 覆写建议成立：旧句确实被新句取代
OUT_REJECTED = "rejected"     # 覆写建议不成立：旧句仍有效，属误判
OUT_UNKNOWN = "unknown"       # 观察期内未出现可判信号


def _new_log_id() -> str:
    """时间戳前缀 + 6 位随机后缀。同一秒内多条也不会撞。"""
    return f"{time.strftime('%Y%m%dT%H%M%S')}-{os.urandom(3).hex()}"


def enabled() -> bool:
    """默认开启。

    observe 只追加一行日志，不读改写结果、异常全部吞掉；判据是字面骨架 Dice，
    无模型加载、无向量编码。记忆写入本来就不频繁，常开的代价只有一次本地字典比对。

    需要停时显式设 LIQUID_INTENT_SHADOW=0——默认值写成「不等于 0」而不是「等于 1」，
    是因为后者会让任何一个没继承到环境变量的子进程静默关掉观察，日志就断片了。
    """
    return os.environ.get("LIQUID_INTENT_SHADOW", "1") != "0"


def _ev_field(evidence: object, name: str) -> str:
    """兼容证据对象与 dict 两种形态，取字符串字段。"""
    if isinstance(evidence, dict):
        return str(evidence.get(name) or "")
    return str(getattr(evidence, name, "") or "")


def reconcile(anchor_id: str, evidences: list, log: str | None = None) -> dict:
    """按当前证据状态回填同 anchor 待判定记录的 outcome（自动闭环）。

    判据只看可观测状态，不猜未来：
    - target 已被 ``superseded_by`` 标记 → ``confirmed``（真实覆写发生）；
    - target 已被 ``invalidated_at`` 失效 → ``rejected``（非本建议路径失效）；
    - target 仍活跃，或已不在库中 → 保持 pending，不提前判 rejected。

    ``evidences`` 为同 anchor 的证据对象或 dict 列表（含 id / superseded_by / invalidated_at）。
    返回 ``reconciled / confirmed / rejected / pending`` 计数。
    """
    counts = {"reconciled": 0, "confirmed": 0, "rejected": 0, "pending": 0}
    p = Path(log or os.environ.get("LIQUID_INTENT_SHADOW_LOG", DEFAULT_LOG))
    if not p.is_file():
        return counts
    recs = _load(p)
    by_id = {_ev_field(e, "id"): e for e in evidences}
    for lid, record in recs.items():
        if record.get("anchor_id") != anchor_id:
            continue
        if record.get("act") != "supersede":
            continue
        if record.get("outcome") in (OUT_CONFIRMED, OUT_REJECTED):
            continue
        target = record.get("target") or ""
        evidence = by_id.get(target)
        if evidence is None:
            counts["pending"] += 1
            continue
        superseded = _ev_field(evidence, "superseded_by")
        invalidated = _ev_field(evidence, "invalidated_at")
        if superseded:
            outcome, note = OUT_CONFIRMED, f"superseded_by={superseded}"
        elif invalidated:
            outcome, note = OUT_REJECTED, "invalidated_at"
        else:
            counts["pending"] += 1
            continue
        if backfill(lid, outcome, note, log=str(p)):
            counts["reconciled"] += 1
            counts[outcome] += 1
    return counts


def _state_evidences(state: object) -> list:
    """从 WorkspaceState / dict / 对象形态取出证据列表；缺字段返回空表。"""
    if state is None:
        return []
    ev = state.get("evidences") if isinstance(state, dict) else getattr(state, "evidences", None)
    return list(ev or [])


def reconcile_state(state: object, log: str | None = None) -> dict:
    """整份状态恢复/载入后重新回填：按 anchor_id 分组证据，逐锚点调用 reconcile。

    ``state`` 可为 WorkspaceState、含 ``evidences`` 列表的 dict，或同名属性对象；
    缺字段静默跳过。计数口径与 ``reconcile`` 一致：reconciled / confirmed / rejected / pending。
    """
    totals = {"reconciled": 0, "confirmed": 0, "rejected": 0, "pending": 0}
    by_anchor: dict[str, list] = {}
    for ev in _state_evidences(state):
        aid = _ev_field(ev, "anchor_id")
        if aid:
            by_anchor.setdefault(aid, []).append(ev)
    for aid, evs in by_anchor.items():
        counts = reconcile(aid, evs, log=log)
        for key in totals:
            totals[key] += counts[key]
    return totals


def observe(anchor_id: str, content: str, olds: list[tuple[str, str]],
            agent_id: str = "") -> dict | None:
    """跑一次判定并落盘。olds 必须是 [(evidence_id, content)]，且已限定同 anchor。

    返回落盘记录；关闭或出错时返回 None。

    判定引擎两套并存，默认走 gate，设 LIQUID_INTENT_ENGINE=analyze 回退：

    - gate（默认）：decision 五态 supersede / append / duplicate / disjoint /
      cross_scope，并把结构差异明细写进 gate_detail。act 仍是二值——只有 supersede
      触发覆盖，append 与 duplicate 都只要求合并或跳过，不覆盖旧版。
    - analyze：老的二态 act + 三态 decision，保留用于对照。

    为什么保留 analyze 而不是删掉：老日志已按三态回填过 outcome，两套口径混着算
    precision 会把结论搅乱。每条记录都带 engine 字段，统计时按它分组。
    """
    if not enabled() or not olds:
        return None
    try:
        base = {
            "log_id": _new_log_id(),
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "anchor_id": anchor_id,
            "agent_id": agent_id,
            "new_head": content[:120],
            "outcome": "",
        }

        if os.environ.get("LIQUID_INTENT_ENGINE", "gate") != "analyze":
            from .gate import gate as _gate

            g = _gate(content, [c for _, c in olds], anchor=anchor_id)
            rec = {
                **base,
                "engine": "gate",
                "act": "supersede" if g.decision == "supersede" else "ignore",
                "decision": g.decision,
                "score": round(float(g.score), 4),
                "target": olds[g.index][0] if g.index >= 0 else None,
                "gate_detail": g.diff,
            }
        else:
            from .analysis import analyze
            from .cognition import Candidate

            frame = analyze(content, [Candidate(k, c) for k, c in olds])
            rec = {
                **base,
                "engine": "analyze",
                "act": frame.act.value,
                # 与 act 并存的第三态标记：act=ignore 里既有「确实无关」也有「判不准」，
                # 只有 decision 能分开。回填 outcome 时按它分组，才不会把两类混在一起算准率。
                "decision": ("insufficient" if "insufficient" in (frame.reason or [])
                             else "supersede" if frame.act.value == "supersede" else "disjoint"),
                "score": round(float(frame.score), 4),
                "target": frame.target,
                "reason": frame.reason,
            }

        p = Path(os.environ.get("LIQUID_INTENT_SHADOW_LOG", DEFAULT_LOG))
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec
    except Exception:
        return None  # fail-open：影子观察不能影响真实写入


def backfill(log_id: str, outcome: str, note: str = "",
             log: str | None = None) -> bool:
    """给一条已落盘的判定补真实结局。append-only，不重写原行。

    为什么不改写原行：日志可能正被读，重写要整文件加锁+重排，老机器上不划算；
    追加一行回写记录，读的时候合并即可，也保留了「什么时候知道了什么」。
    返回 True 表示写入成功；log_id 为空或文件不存在返回 False。
    """
    if not log_id:
        return False
    if outcome not in (OUT_CONFIRMED, OUT_REJECTED, OUT_UNKNOWN):
        raise ValueError(f"outcome 只能是 confirmed/rejected/unknown，收到 {outcome!r}")
    p = Path(log or os.environ.get("LIQUID_INTENT_SHADOW_LOG", DEFAULT_LOG))
    if not p.is_file():
        return False
    try:
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "log_id": log_id,
                "outcome": outcome,
                "note": note,
                "backfill_ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }, ensure_ascii=False) + "\n")
        return True
    except Exception:
        return False


def _load(p: Path) -> dict[str, dict]:
    """把 jsonl 读成 {log_id: record}，回填行覆盖判定行的 outcome。

    历史行没有 log_id（加闭环之前的），按出现顺序补 `legacy-N`，
    这样它们的统计口径和以前一致，不会因为升级把老账丢掉。
    """
    recs: dict[str, dict] = {}
    legacy = 0
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        lid = r.get("log_id") or ""
        if not lid:
            legacy += 1
            lid = f"legacy-{legacy}"
            r["log_id"] = lid
        if "act" in r:  # 判定行
            r.setdefault("outcome", "")
            recs[lid] = r
        elif lid in recs:  # 回填行
            recs[lid]["outcome"] = r.get("outcome", "")
            if r.get("note"):
                recs[lid]["outcome_note"] = r["note"]
    return recs


def stats(log: str | None = None) -> dict:
    """汇总影子日志：判定分布 + 结局回填率 + 已回填样本的判对率。

    新增三项是为了回答「能不能开闸」：只看 acts 分布判断不了准确率，
    必须知道 supersede 里有多少被真实结局证实、多少被推翻。
    """
    p = Path(log or os.environ.get("LIQUID_INTENT_SHADOW_LOG", DEFAULT_LOG))
    if not p.is_file():
        return {"records": 0}
    recs = _load(p)
    acts: dict[str, int] = {}
    outs: dict[str, int] = {}
    sup: list[dict] = []
    for r in recs.values():
        a = r.get("act", "?")
        acts[a] = acts.get(a, 0) + 1
        o = r.get("outcome") or "pending"
        outs[o] = outs.get(o, 0) + 1
        if a == "supersede":
            sup.append(r)
    judged = [r for r in recs.values()
              if r.get("outcome") in (OUT_CONFIRMED, OUT_REJECTED)]
    hit = sum(1 for r in judged if r["outcome"] == OUT_CONFIRMED)
    return {
        "records": len(recs),
        "acts": acts,
        "supersede": len(sup),
        "outcomes": outs,
        "backfilled": len(judged),
        "precision": (round(hit / len(judged), 4) if judged else None),
        "samples": sup[-10:],
    }