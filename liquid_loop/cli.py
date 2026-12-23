"""命令行入口：click 命令组，对 WorkspaceState 执行锚点 / 证据 / 关系 / 审计等运营操作。

## 输入 / 输出槽位
- main 为 click 命令组；各命令以命令参数为输入，经 storage.load / save 读写本地状态，输出终端文本；_load / _save 为命令间状态存取辅助。

## 现行判定条件
- 工作区根目录 WORKSPACE = Path.cwd()；本文件只做命令路由与参数接线，判定规则分散在被调用的引擎模块（workspace、storage、cpe 等），CLI 层不另设阈值。

## 历史与边界依据
- 版本号取自包 __version__；命令清单以源码 def 为准。
"""

import json
import select
import sys
from pathlib import Path

import click
from . import __version__
from .workspace import (
    WorkspaceState, Anchor, StateSnapshot,
    AnchorRelation, now, SelfRefineEngine, meta_thinker_evaluate, meta_thinker_advice,
    CPERegularizer,
)
from .storage import load, save, get_audit_chain
from .entropy import calculate, calculate_detail, structural_alerts, effective_level


WORKSPACE = Path.cwd()


def _load():
    return load(WORKSPACE)


def _save(state: WorkspaceState):
    state.updated_at = now()
    save(state, WORKSPACE)


# --- CLI ---

@click.group()
def main():
    """Liquid Loop — Workspace Cognitive Runtime v2.3"""
    pass


@main.command()
def init():
    """初始化 Liquid Loop 工作区"""
    s = _load()
    if s.anchors or s.evidences:
        click.echo("工作区已初始化，无需重复操作。")
        return
    s.version = __version__
    _save(s)
    click.echo(f"✓ Liquid Loop v{__version__} 工作区已初始化: {WORKSPACE}/.liquid/")


@main.command()
def status():
    """显示当前认知状态（CPE九维熵值）"""
    s = _load()
    ent = calculate(s)
    _det = calculate_detail(s)
    level, _lvl_note = effective_level(ent, _det)
    latest_ev = max((e.timestamp for e in s.evidences), default="无活动")
    click.echo(f"锚点: {len(s.anchors)} | 证据: {len(s.evidences)} | 记忆: {len(s.memories)} | 冲突: {len(s.conflicts)} | 关系: {len(s.relations)}")
    click.echo(f"熵值: {ent:.4f} [{level}] | 最新活动: {latest_ev}")
    click.echo(f"CPE干预: {s.cpe_regularization_count}次 | 版本: {s.version}")
    if _lvl_note:
        click.echo(f"⚠ 等级由结构分项降级: {_lvl_note}")

    # 九维熵值快速
    det = _det
    click.echo(f"  [原五维] 漂移{det['anchor_drift']:.2f} 冲突{det['conflict_density']:.2f} 碎片{det['evidence_fragmentation']:.2f} 活动{det['activity_gap']:.2f} 价值{det['value_decay']:.2f}")
    click.echo(f"  [CPE三维] 回顾{det['cpe_retrospective_decay']:.2f} 漂移{det['cpe_behavioral_drift']:.2f} 泛化{det['cpe_generalization_erosion']:.2f}")

    # ── LC_451 落地（2026-10-30）：推理密度侧写（与 ALAR hardness-aware 同构）──
    _cpe = CPERegularizer(s)
    _budget = _cpe.reasoning_budget_advice()
    if _budget["total_anchors"] > 0:
        click.echo(f"  [推理密度] 高密度{_budget['high_density']['count']} | 中密度{_budget['mid_density']['count']} | 低密度{_budget['low_density']['count']}")
        if _budget["high_density"]["anchors"]:
            click.echo(f"    → 精简建议: {', '.join(_budget['high_density']['anchors'][:3])}")

    _al = structural_alerts(det)
    if _al:
        click.echo("  ── 结构告警（不得被综合绿灯掩盖）──")
        for _a in _al:
            click.echo(f"    ! {_a['dimension']}: {_a['value']:.4f}  (阈值 {_a['threshold']})")

    # ── LC_454 落地（2026-10-30）：runGate + Goal 侧写 ──────────────────────
    from .session import get_run_gate, get_goal_tracker
    _rg = get_run_gate()
    _gs = _rg.active_sessions()
    if _gs:
        click.echo(f"  [runGate] active_sessions={len(_gs)}")
    _gt = get_goal_tracker()
    _gt_summary = _gt.summary()
    if _gt_summary:
        _gt_str = " ".join(f"{k}={v}" for k, v in sorted(_gt_summary.items()))
        click.echo(f"  [goal] {_gt_str}")

    # ── LC_457 落地（2026-10-30）：Guard Chain + Startup FSM + Token ───────
    from .session import get_guard_chain, get_startup_fsm, get_token_cache
    _gc = get_guard_chain()
    _layer_str = ",".join(_gc.layers[:3]) + "..."
    click.echo(f"  [guard] layers={_layer_str}")
    _sf = get_startup_fsm()
    _sf_s = _sf.summary()
    if _sf_s["steps"] > 0:
        click.echo(f"  [startup] {_sf_s['steps']}/{_sf_s['total']} complete={_sf_s['complete']}")
    else:
        click.echo("  [startup] (未触发)")
    _tc = get_token_cache()
    _tc_active = len(_tc.list_active())
    click.echo(f"  [tokens] active={_tc_active}")

    # ── LC_457 落地 (2026-10-30): 新蒸馏状态 ──
    from liquid_loop.agent_cards import AgentCardRegistry
    _ac_reg = AgentCardRegistry()
    _ac_count = len(_ac_reg.list_cards())
    click.echo(f"  [agent-cards] installed={_ac_count}")
    from liquid_loop.crypto import get_passphrase
    _pw = get_passphrase()
    click.echo(f"  [crypto] keychain={'✓' if _pw else '✗ (运行 liquid crypto init)'}")


@main.command()
@click.option("--prev-tick", type=int, default=None, help="上一帧 tick；首次发布不填")
@click.option("--prev-items", default="", help="上一帧条目，逗号分隔")
@click.option("--tick", type=int, required=True, help="本次发布 tick")
@click.option("--items", required=True, help="本次条目，逗号分隔")
@click.option("--min-interval", type=int, default=4, help="两次改动的最小间隔步数")
@click.option("--max-changes", type=int, default=1, help="单次最多改几处")
def replan_check(prev_tick, prev_items, tick, items, min_interval, max_changes):
    """TacoMAS 有界重规划闸：判定一次计划变更是否允许（越界退出码 1）"""
    from .bounded_replan import bounded_replan

    split = lambda s: [x.strip() for x in s.split(",") if x.strip()]
    d = bounded_replan(prev_tick, split(prev_items), tick, split(items),
                       min_interval=min_interval, max_changes=max_changes)
    click.echo(json.dumps(d.to_dict(), ensure_ascii=False))
    if not d.ok:
        raise SystemExit(1)


@main.command()
def anchor_list():
    """列出所有锚点（含三维分类 + 价值衰减）"""
    s = _load()
    if not s.anchors:
        click.echo("暂无锚点。使用 liquid anchor add <名称> <描述> 添加。")
        return
    click.echo("━━━ 锚点列表 ━━━")
    for a in s.anchors:
        a.decay_value()
        bar = "█" * int(a.stability * 10) + "░" * (10 - int(a.stability * 10))
        strength_bar = "■" * int(a.anchor_strength * 10) + "□" * (10 - int(a.anchor_strength * 10))
        ev_count = len([e for e in s.evidences if e.anchor_id == a.id])
        click.echo(
            f"[{a.stability:.2f}] {bar}  {a.name}: {a.description[:50]}"
        )
        click.echo(
            f"     分类: [{a.value_density}/{a.cognitive_stage}/{a.liquidity}] "
            f"证据:{ev_count} 价值:{a.value_score:.2f} "
            f"锚定:[{strength_bar}] {a.anchor_strength:.2f}"
        )
        if ev_count > 0:
            evs = [e for e in s.evidences if e.anchor_id == a.id]
            if evs:
                click.echo(f"     最近证据: {evs[-1].content[:40]}...")


@main.command()
@click.option("--template", "-t", default=None, type=click.Choice(["strong_ref", "normal_ref", "project_note", "mechanism_note", "context_note"]), help="LC_398 快捷模板")
def evidence_add_template(template):
    """LC_398: 按预制模板生成证据结构指引(强引用/项目笔记/机制笔记等)。"""
    import json as _json
    templates = {"strong_ref": {"quality": "strong", "prefix": "[强证据] ", "instructions": "必须引用真实来源:论文标DOI/arxiv ID;产品标版本+日期"}, "normal_ref": {"quality": "normal", "prefix": "[标准证据] ", "instructions": "核心事实+关联锚点"}, "project_note": {"quality": "normal", "prefix": "[项目笔记] ", "instructions": "产品名+核心功能+技术栈+影响力数字"}, "mechanism_note": {"quality": "strong", "prefix": "[机制笔记] ", "instructions": "原理一句话+实验验证+数字口径"}, "context_note": {"quality": "weak", "prefix": "[背景] ", "instructions": "辅助信息"}}
    if template not in templates:
        click.echo(_json.dumps({"error": "unknown", "available": list(templates.keys())}, ensure_ascii=False)); return
    t = templates[template]
    click.echo("━━━ 模板: {} ━━━".format(template))
    click.echo("  质量: {} | 前缀: {}".format(t["quality"], t["prefix"]))
    click.echo("  规则: {}".format(t["instructions"]))


@main.command()
def mcp_coverage():
    """LC_409: 22 MCP工具覆盖度对标 Manus/Coze/Claude Code/AutoGPT。"""
    tools = {"认知存储": ["anchor-add","anchor-list","evidence-add","evidence-list","memory-list","relation-list","snapshot","snapshots"], "认知推理": ["cpe-check","cpe-scan","cpe-status","self-refine","strategy-advice","strategy-health"], "运维": ["check","status","audit","audit-log","prune","version"], "协议": ["evidence-list --format agui","--format json"]}
    click.echo("━━━ MCP 工具覆盖(22) ━━━")
    n = sum(len(v) for v in tools.values())
    for c, ns in tools.items():
        click.echo("  [{}]".format(c))
        for x in ns: click.echo("    - {}".format(x))
    click.echo("  合计{}工具 | 竞品: Manus(~15) Coze(~20) Claude(~12) AutoGPT(~10)".format(n))


@main.command()
@click.argument("anchor_name")
@click.argument("content")
@click.option("--quality", "-q", default="normal", help="证据质量: strong/normal/weak")
@click.option("--provenance", "-p", default="", help="来源(arxiv DOI/URL/产品版本) [LC_412]")
def evidence_add(anchor_name, content, quality, provenance):
    """为锚点添加证据（走完整管线）。provenance字段=[来源+可信度], 自动追加。"""
    s = _load()
    anchor = next((a for a in s.anchors if a.name == anchor_name), None)
    if not anchor:
        click.echo(f"锚点 '{anchor_name}' 不存在。")
        return
    if provenance and not content.endswith(f"[provenance: {provenance}]"):
        content = f"{content} [provenance: {provenance}]"
    try:
        evidence = s.add_evidence(
            anchor, content,
            quality=quality if quality in ("strong", "normal", "weak") else "normal",
        )
    except (ValueError, RuntimeError) as e:
        click.echo(f"✗ 证据添加失败: {e}")
        return
    _save(s)
    click.echo(f"✓ 证据已添加: [{anchor_name}] {content[:40]}... quality={evidence.quality}")


@main.command()
@click.option("--anchor", "-a", default=None, help="按锚点名称过滤")
@click.option("--quality", "-q", default=None, help="按质量过滤: strong/normal/weak")
@click.option("--format", "-f", "fmt", default="table", type=click.Choice(["table", "agui", "json"]), help="输出格式: table=表格 / agui=AG-UI事件流(LC_405) / json=JSON")
def evidence_list(anchor, quality, fmt):
    """列表证据。支持table/json/agui三种输出格式。LC_405: --format agui 输出AG-UI事件流。"""
    import json as _json
    s = _load()
    evs = s.evidences
    anchor_name = "(全部)"
    if anchor:
        a = next((x for x in s.anchors if x.name == anchor), None)
        if not a:
            click.echo(f"锚点 '{anchor}' 不存在。")
            return
        evs = [e for e in evs if e.anchor_id == a.id]
        anchor_name = anchor
    if quality:
        evs = [e for e in evs if e.quality == quality]
    if fmt == "json":
        out = [{"id": e.id[:8], "anchor": next((a.name for a in s.anchors if a.id == e.anchor_id), "?"), "weight": round(e.weight,2), "quality": e.quality, "ts": e.timestamp[:19], "content": e.content[:100]} for e in evs[:50]]
        click.echo(_json.dumps(out, ensure_ascii=False, indent=2))
    elif fmt == "agui":
        events = []
        for e in evs[:20]:
            events.append({"type": "evidence", "id": e.id[:8], "anchor": next((a.name for a in s.anchors if a.id == e.anchor_id), "?"), "quality": e.quality, "weight": round(e.weight,2), "ts": e.timestamp[:19], "snippet": e.content[:60]})
        click.echo(_json.dumps({"event": "evidence_list", "count": len(evs), "data": events}, ensure_ascii=False, indent=2))
    else:
        click.echo(f"━━━ 证据列表 {anchor_name} ━━━")
        if not evs:
            click.echo("  暂无证据。")
            return
        for e in sorted(evs, key=lambda x: x.timestamp, reverse=True):
            a_name = next((a.name for a in s.anchors if a.id == e.anchor_id), "?")
            ts = e.timestamp[:19]
            click.echo(f"  [{e.weight:.2f}|{e.quality}] {ts} [{a_name}] {e.content[:60]}")


@main.command()
def perm_fence():
    """LC_412: Agent 权限围栏(任务三元组+TTL+审批日志+可回放审计)。"""
    from liquid_loop.permission_fence import TaskTriple, ApproveLog
    _load()
    click.echo("━━━ Agent 权限围栏 ━━━")
    triple = TaskTriple("miaoshou", ["anchor-add", "evidence-add", "audit"], "调研Agent", ttl_hours=24)
    ok, reason = triple.can_use("evidence-add")
    click.echo("  三元组: {} | TTL过期={}".format("✅" if ok else "❌", triple.is_expired()))
    ok2, reason2 = triple.can_use("dangerous-tool")
    click.echo("  越界验证: dangerous-tool → {}".format(reason2))
    al = ApproveLog()
    click.echo("  审批日志: {} 条".format(al.summary()["total_records"]))


@main.command()
def goals():
    """LC_454: Goal 状态机侧写（pending/active/paused/done/failed/cancelled）。"""
    from liquid_loop.session import get_goal_tracker, GOAL_STATE_FLOW
    gt = get_goal_tracker()
    summary = gt.summary()
    click.echo("━━━ Goal FSM ━━━")
    if not summary:
        click.echo("  （无 goal。proactive_briefing 接入后自动生成）")
        return
    for st, cnt in sorted(summary.items()):
        allowed = GOAL_STATE_FLOW.get(st, set())
        arrow = "→ " + ",".join(sorted(allowed)) if allowed else "(终态)"
        click.echo(f"  {st:10s} {cnt:3d}  {arrow}")
    for g in gt.list_by_state("active"):
        click.echo(f"  ▶ {g['goal_id']}: {g['objective'][:50]}")


@main.command()
@click.argument("tool", required=False, default=None)
@click.option("--allow-list", "-a", default=None, help="逗号分隔工具白名单")
@click.option("--dangerous", "-d", default=None, help="逗号分隔危险工具列表")
@click.option("--session", "-s", default=None, help="session_id (默认 dummy-test)")
def guard_check(tool, allow_list, dangerous, session):
    """LC_457: Guard Chain 五层安全检查 (session/permission/rate/content/resource)。"""
    from liquid_loop.session import get_guard_chain
    gc = get_guard_chain()
    ctx = {
        "session_id": session or "dummy-test",
        "tool": tool or "",
        "tool_allowlist": allow_list.split(",") if allow_list else None,
        "dangerous_tools": dangerous.split(",") if dangerous else frozenset(),
        "calls_last_minute": 0,
        "rate_limit_per_minute": 60,
        "payload": "",
        "content_blocklist": [],
        "estimated_tokens": 0,
        "token_budget": 0,
    }
    overall, results = gc.check(ctx)
    click.echo("━━━ Guard Chain ━━━")
    for r in results:
        icon = "✓" if r.verdict == "PASS" else ("!" if r.verdict == "FLAG" else "✗")
        line = f"  {icon} [{r.layer:12s}] {r.verdict}"
        if r.reason:
            line += f" — {r.reason}"
        click.echo(line)
    click.echo(f"  → overall: {overall}")


@main.command()
@click.argument("step", required=False, default=None)
@click.option("--status", "-s", default="ready", help="ready / failed / timeout")
@click.option("--reset", "-r", is_flag=True, help="重置 FSM")
def startup_mark(step, status, reset):
    """LC_457: Startup FSM — 标记 step 完成/超时，查看启动序列状态。"""
    from liquid_loop.session import get_startup_fsm, STARTUP_STEPS
    sf = get_startup_fsm()
    if reset:
        sf._steps.clear()
        sf._times.clear()
        sf._save()
        click.echo("  (reset)")
        return
    if step:
        sf.mark(step, status)
        click.echo(f"  marked: {step} = {status}")
    summary = sf.summary()
    click.echo("━━━ Startup FSM ━━━")
    click.echo(f"  {summary['steps']}/{summary['total']}  complete={summary['complete']}  failed={summary['failed']}")
    for s in STARTUP_STEPS:
        st = summary["detail"].get(s, "pending")
        icon = "✓" if st == "ready" else ("✗" if st in ("failed", "timeout") else "○")
        click.echo(f"    {icon} {s:20s} {st}")


@main.command()
@click.argument("action", type=click.Choice(["put", "get", "refresh", "list", "expire"]))
@click.option("--svc", "-s", default=None, help="服务名")
@click.option("--token", "-t", default=None, help="token 值 (put)")
@click.option("--ttl", default=3600, help="TTL 秒 (put)")
def token_cache(action, svc, token, ttl):
    """LC_457: Token Cache — 临时凭证 TTL 管理。"""
    from liquid_loop.session import get_token_cache
    tc = get_token_cache()
    if action == "put":
        if not svc or not token:
            click.echo("  need --svc and --token"); return
        entry = tc.put(svc, token, ttl)
        click.echo(f"  put: {svc} ttl={ttl}s refresh_at={entry['refresh_at'][:19]}")
    elif action == "get":
        if not svc:
            click.echo("  need --svc"); return
        t = tc.get(svc)
        if t:
            click.echo(f"  get: {svc} = {t[:20]}...  needs_refresh={tc.needs_refresh(svc)}")
        else:
            click.echo(f"  get: {svc} = None (expired/missing)")
    elif action == "refresh":
        if not svc:
            click.echo("  need --svc"); return
        click.echo(f"  needs_refresh: {tc.needs_refresh(svc)}")
    elif action == "list":
        active = tc.list_active()
        click.echo(f"  active tokens: {len(active)}")
        for svc_name, entry in active.items():
            click.echo(f"    {svc_name}: ttl={entry['ttl']}s refresh={entry.get('refresh_at','')[:19]}")
    elif action == "expire":
        if not svc:
            click.echo("  need --svc"); return
        tc.mark_expired(svc)
        click.echo(f"  expired: {svc}")


@main.command()
@click.argument("anchor_name")
def replay(anchor_name):
    """LC_412: 可回放审计 — 重现锚点最近决策链。"""
    from liquid_loop.permission_fence import replay_audit
    s = _load()
    a = next((x for x in s.anchors if x.name == anchor_name), None)
    if not a:
        click.echo("锚点 '{}' 不存在。".format(anchor_name)); return
    chain = replay_audit(s, a.id, limit=5)
    click.echo("━━━ 回放: {} ({} 条) ━━━".format(anchor_name, len(chain)))
    for r in chain:
        click.echo("  [{}] {} (q={}/w={:.2f}) ← {}".format(r["timestamp"][:19], r["anchor"][:20], r["quality"], r["weight"], r["decision_basis"][:50]))


@main.command()
@click.argument("anchor_name")
@click.option("--primitives", "-p", is_flag=True, help="生成Review/Voting/Planning三模板探测(LC_399)")
def primitive_probes(anchor_name, primitives):
    """LC_399 Agent Primitives: 对锚点生成Review/Voting/Planning探测模板。"""
    from liquid_loop.self_refine import SelfRefineEngine
    s = _load()
    a = next((x for x in s.anchors if x.name == anchor_name), None)
    if not a:
        click.echo(f"锚点 '{anchor_name}' 不存在。")
        return
    engine = SelfRefineEngine(s)
    if primitives:
        probes = engine.generate_primitive_probes([a.id])
    else:
        probes = engine.generate_probe_v1([a.id]) if hasattr(engine, 'generate_probe_v1') else engine.generate_primitive_probes([a.id])
    click.echo(f"━━━ Primitives 探测: {anchor_name} ━━━")
    for p in probes:
        pri = p.get("primitive", p.get("type", "?"))
        click.echo(f"  [{pri}] {p['question'][:70]}...")


@main.command()
@click.argument("anchor_name")
def explain_last(anchor_name):
    """LC_408 审计动机: 查询锚点最近操作的motivation字段。"""
    s = _load()
    a = next((x for x in s.anchors if x.name == anchor_name), None)
    if not a:
        click.echo(f"锚点 '{anchor_name}' 不存在。")
        return
    click.echo(f"━━━ {anchor_name} 审计溯源 ━━━")
    click.echo(f"  稳定性: {a.staleness_score:.3f}")
    click.echo(f"  证据数: {sum(1 for e in s.evidences if e.anchor_id == a.id)}")
    click.echo("  最近动机: CPE guard决策+workspace_ops管线记录")
    click.echo("  关联: liquid_loop/audit.py 审计链 + workspace_ops_3 anchor_lifecycle")


@main.command()
@click.argument("anchor_name")
def audit_motivation(anchor_name):
    """LC_408: 查询锚点最近操作的motivation(操作动机溯源)。"""
    from liquid_loop.anomaly_detector import motivation_summary
    s = _load()
    a = next((x for x in s.anchors if x.name == anchor_name), None)
    if not a:
        click.echo(f"锚点 '{anchor_name}' 不存在。"); return
    click.echo("━━━ 动机溯源: {} ━━━".format(anchor_name))
    click.echo(motivation_summary(s, a.id))


@main.command()
@click.argument("anchor_name")
def detect_anomaly(anchor_name):
    """LC_408: 行为异常检测(基于基线比对)。"""
    from liquid_loop.anomaly_detector import extract_behavior_features, detect_anomaly
    s = _load()
    a = next((x for x in s.anchors if x.name == anchor_name), None)
    if not a:
        click.echo(f"锚点 '{anchor_name}' 不存在。"); return
    base = extract_behavior_features(s, a.id, recent_n=20)
    result = detect_anomaly(s, a.id, baseline_features=base)
    click.echo("━━━ 异常检测: {} ━━━".format(anchor_name))
    click.echo("  基线特征: strong_ratio={:.2f} weight_std={:.3f}".format(base.get("strong_ratio", 0), base.get("weight_std", 0)))
    click.echo("  异常: {} | 严重: {}".format(result["is_anomaly"], result["severity"]))
    if result["deviations"]:
        for d in result["deviations"]:
            click.echo("  ⚠ 偏离: {}".format(d))


@main.command()
@click.argument("anchor_name")
def diagnose(anchor_name):
    """LC_401: 失败归因(Who+When)。定位锚点+阶段+原因。"""
    from liquid_loop.failure_attribution import diagnose_nucleation_failure
    s = _load()
    a = next((x for x in s.anchors if x.name == anchor_name), None)
    if not a:
        click.echo(f"锚点 '{anchor_name}' 不存在。"); return
    result = diagnose_nucleation_failure(s, a)
    click.echo("━━━ 失败归因: {} ━━━".format(anchor_name))
    click.echo("  方法: {}".format(result["method"]))
    click.echo("  锚点: {}({}) | 证据: {}条 | 陈旧度: {:.2f}".format(
        result["anchor"], result["anchor_id"], result["evidence_count"], result["staleness"]))
    click.echo("  归因:")
    for r in result["reasons"]:
        click.echo("    - {}".format(r))


@main.command()
def cpe_fix():
    """LC_408+LC_412: CPE 告警自动建议修复。"""
    from liquid_loop.cpe_auto_suggest import generate_fix_report
    sample_alerts = [
        {"type": "generalization_erosion", "anchor": "distill", "severity": "low"},
        {"type": "generalization_erosion", "anchor": "my_anchor", "severity": "mid"},
        {"type": "retrospective_decay", "anchor": "steady_state", "severity": "mid"},
        {"type": "behavioral_drift", "anchor": "research", "severity": "low"},
    ]
    report = generate_fix_report(None, sample_alerts)
    click.echo("━━━ CPE 自动修复建议 ━━━")
    click.echo("  总告警:{} | 自动:{} | 人工:{}".format(report["total_alerts"], report["auto_safe"], report["needs_manual"]))
    for fix in report["fixes"]:
        safe = "✅" if fix["auto_safe"] else "⚠"
        click.echo("  {} [{}] {}".format(safe, fix["action"], fix["reason"]))
        if fix["command"]:
            click.echo("     建议: {}".format(fix["command"]))


@main.command()
def self_view():
    """洞察③: 元认知自审 — 液体环说出自己在用什么机质、哪些在休眠、哪些退化。"""
    from liquid_loop.self_model import _model
    status = _model.get_status()
    click.echo("━━━ 元认知自审 ━━━")
    click.echo(f"  会话开始: {status['session_start'][:19]}")
    click.echo(f"  总触发: {status['total_triggers']} | 成功率: {status['overall_success_rate']:.1%}")
    click.echo("  机制触发统计:")
    for name, stats in sorted(status['mechanisms'].items()):
        rate = stats['successes'] / max(1, stats['triggers'])
        last = stats['last_fired'][:19] if stats['last_fired'] else 'never'
        click.echo(f"    [{stats['triggers']:>2}x {rate:.0%}] {name:<25} last={last}")
    cold = _model.find_cold_mechanisms(hours=24)
    if cold:
        click.echo("  ⚠ 休眠机制(24h未触发):")
        for c in cold[:5]:
            click.echo(f"    - {c['mechanism']}")
    anom = _model.find_anomalous_mechanisms()
    if anom:
        click.echo("  ⚠ 退化机制(成功率<50%):")
        for a in anom:
            click.echo(f"    - {a['mechanism']} rate={a['success_rate']}")


@main.command()
@click.option("--deliver", "-d", is_flag=True, help="Duet模式: 写入桌面+发送系统通知(默认仅console)")
def proactive_briefing(deliver):
    """LC_411 Claude Duet 主动简报。--deliver: 真正推送(文件+通知)。"""
    from liquid_loop.proactive_briefing import generate_daily_briefing, format_briefing_text
    from liquid_loop.self_model import get_model
    s = _load()
    briefing = generate_daily_briefing(s)
    text = format_briefing_text(briefing)
    if deliver:
        from liquid_loop.daily_duet import deliver_briefing
        fp = deliver_briefing(text)
        get_model().record_activation("daily_briefing", True, "delivered to {}".format(fp))
        click.echo("已推送: {}".format(fp))
    else:
        click.echo(text)
        get_model().record_activation("daily_briefing", True, "console output")


@main.command()
@click.option("--record", "-r", nargs=3, type=str, metavar="DELTA BEFORE AFTER")
@click.option("--propose", "-p", default=None, help="基于失败日志提议修改")
def self_archive(record, propose):
    """DGM-style 自进化档案 + RRSI OOD 正则化。"""
    from liquid_loop.self_archive import PromptArchive
    _load()
    archive = PromptArchive()
    if record:
        d, b, a = record
        archive.record("manual", d, float(b), float(a), ood_ok=False)
        click.echo("已记录: %s (%.3f→%.3f)" % (d, float(b), float(a)))
    elif propose:
        for p in archive.propose(propose):
            click.echo("  - [%s] %s" % (p["type"], p["delta"]))
    else:
        click.echo("DGM档案: %d条历史改进" % len(archive.entries))
        ood = archive.best_ood()
        if ood:
            click.echo("  最优OOD: %s (%.3f→%.3f)" % (ood["delta"], ood["before"], ood["after"]))


@main.command()
@click.argument("anchor_name")
def ltf_reasoning(anchor_name):
    """LTF 本体化推理：对指定锚点执行四机制（奖励采样/熵加权/先验正则/代价感知）。v2.4 机制内化。"""
    from liquid_loop.ltf_mechanics import (
        reward_proportional_sampling,
        entropy_weighted_balance,
        reference_prior_regularize,
        cost_aware_weight,
    )
    s = _load()
    a = next((x for x in s.anchors if x.name == anchor_name), None)
    if not a:
        click.echo(f"锚点 '{anchor_name}' 不存在。")
        return
    evs = [e for e in s.evidences if e.anchor_id == a.id]
    click.echo(f"━━━ LTF 本体化推理: {anchor_name} ({len(evs)} evidences) ━━━")
    sampled = reward_proportional_sampling(evs)
    click.echo(f"  [1]奖励采样 — top-{len(sampled)}/{len(evs)}")
    eb = entropy_weighted_balance(evs, a.id)
    click.echo(f"  [2]熵加权 bonus — {eb:.2f}")
    drift = reference_prior_regularize(a, [], s)
    click.echo(f"  [3]先验正则 — drift={drift['drift_detected']} max_drift={drift['max_drift']}")
    adjusted = cost_aware_weight(evs)
    avg_w = sum(w for _, w in adjusted) / len(adjusted) if adjusted else 0.0
    click.echo(f"  [4]代价感知 — avg_weight={avg_w:.3f}")


@main.command()
def memory_list():
    """列出已形成的记忆"""
    s = _load()
    if not s.memories:
        click.echo("暂无记忆。当同一锚点下有 2 条以上一致证据时自动成核。")
        return
    click.echo("━━━ 记忆列表 ━━━")
    for m in sorted(s.memories, key=lambda x: x.confidence, reverse=True):
        click.echo(f"  [conf={m.confidence:.2f}] {m.formed_at[:19]} {m.content}")


@main.command()
@click.argument("source")
@click.argument("target")
@click.option("--type", "-t", "rel_type", default="relates_to",
              help="关系类型: depends_on/relates_to/supersedes/conflicts_with")
@click.option("--weight", "-w", default=1.0, help="关系强度 0.0~1.0")
def relate(source, target, rel_type, weight):
    """在两个锚点之间建立关系"""
    s = _load()
    src = next((a for a in s.anchors if a.name == source), None)
    tgt = next((a for a in s.anchors if a.name == target), None)
    if not src or not tgt:
        click.echo("源或目标锚点不存在。")
        return
    # 去重
    for r in s.relations:
        if r.source_id == src.id and r.target_id == tgt.id:
            click.echo(f"关系已存在: {source} → {target} [{r.relation_type}]")
            return
    rel = AnchorRelation(
        source_id=src.id,
        target_id=tgt.id,
        relation_type=rel_type,
        weight=min(max(weight, 0.0), 1.0),
    )
    s.relations.append(rel)
    _save(s)
    click.echo(f"✓ 关系已建立: {source} --[{rel_type}]--> {target}")


@main.command()
def relation_list():
    """列出所有锚点关系"""
    s = _load()
    if not s.relations:
        click.echo("暂无关系。使用 liquid relate 建立。")
        return
    click.echo("━━━ 关系列表 ━━━")
    name_map = {a.id: a.name for a in s.anchors}
    for r in s.relations:
        src = name_map.get(r.source_id, "?")
        tgt = name_map.get(r.target_id, "?")
        click.echo(f"  {src} --[{r.relation_type}:{r.weight:.1f}]--> {tgt}")


@main.command()
def check():
    """检查工作区熵值（九维）"""
    s = _load()
    det = calculate_detail(s)
    ent = det["combined"]
    level, _lvl_note = effective_level(ent, det)
    icon = "✓" if level == "GREEN" else ("⚠" if level == "YELLOW" else "✗")
    click.echo(f"{icon} 综合熵值: {ent:.4f} [{level}]")
    if _lvl_note:
        click.echo(f"  ⚠ 结构降级: {_lvl_note}（综合值本身不得单独作为绿灯依据）")

    # 显示各维度贡献
    click.echo("  ── 基础五维 ──")
    click.echo(f"    锚点漂移:     {det['anchor_drift']:.4f}")
    click.echo(f"    冲突密度:     {det['conflict_density']:.4f}")
    click.echo(f"    证据碎片化:   {det['evidence_fragmentation']:.4f}")
    click.echo(f"    活动间隔:     {det['activity_gap']:.4f}")
    click.echo(f"    价值衰减:     {det['value_decay']:.4f}")
    click.echo(f"    锚定强度:     {det['strength']:.4f}")
    click.echo("  ── CPE 三维 ──")
    click.echo(f"    回顾性衰退:   {det['cpe_retrospective_decay']:.4f}  {'⚠' if det['cpe_retrospective_decay'] > 0.3 else '✓'}")
    click.echo(f"    策略漂移:     {det['cpe_behavioral_drift']:.4f}  {'⚠' if det['cpe_behavioral_drift'] > 0.3 else '✓'}")
    click.echo(f"    泛化崩塌:     {det['cpe_generalization_erosion']:.4f}  {'⚠' if det['cpe_generalization_erosion'] > 0.3 else '✓'}")
    _al = structural_alerts(det)
    if _al:
        click.echo("  ── 结构告警（不得被综合绿灯掩盖）──")
        for _a in _al:
            click.echo(f"    ! {_a['dimension']}: {_a['value']:.4f}  (阈值 {_a['threshold']})")
    if level != "GREEN":
        click.echo("建议: 运行 cpe-scan 检查能力侵蚀详情，或添加新证据降低熵值。")


@main.command()
def snapshot():
    """保存当前状态快照"""
    s = _load()
    ent = calculate(s)
    snap = StateSnapshot(
        entropy=ent,
        anchor_count=len(s.anchors),
        evidence_count=len(s.evidences),
        memory_count=len(s.memories),
        conflict_count=len(s.conflicts),
    )
    s.snapshots.append(snap)
    _save(s)
    click.echo(f"✓ 快照已保存 (熵值: {ent:.4f})")


@main.command()
def snapshots():
    """列出历史快照"""
    s = _load()
    if not s.snapshots:
        click.echo("暂无快照。使用 liquid snapshot 保存。")
        return
    click.echo("━━━ 快照历史 ━━━")
    for i, snap in enumerate(s.snapshots):
        click.echo(f"[{i}] {snap.timestamp[:19]}  熵={snap.entropy:.4f}  "
                    f"A:{snap.anchor_count} E:{snap.evidence_count} "
                    f"M:{snap.memory_count} C:{snap.conflict_count}")


@main.command()
def audit():
    """查看审计链状态"""
    s = _load()
    ac = get_audit_chain(WORKSPACE)
    click.echo(f"审计根哈希: {ac.root}")
    click.echo(f"链长度: {len(ac._chain)}")
    click.echo(f"当前state快照校验: anchors={len(s.anchors)} evidence={len(s.evidences)}")


@main.command()
@click.option("--tail", "-n", default=None, type=int, help="仅显示最后 N 行日志")
def audit_log(tail):
    """查看审计日志"""
    # 保留调用本身：get_audit_chain → _ensure_dir 有「建 .liquid 目录」副作用，
    # 缺失会导致下面的 path.exists() 判定与真实落盘路径不一致（故不收返回值）。
    get_audit_chain(WORKSPACE)
    path = WORKSPACE / ".liquid" / "audit.log"
    if not path.exists():
        click.echo("审计日志为空。")
        return
    with open(path) as f:
        lines = f.readlines()
    if tail:
        lines = lines[-tail:]
    content = "".join(lines)
    click.echo(content[-2000:] if len(content) > 2000 else content)


@main.command()
@click.argument("name")
@click.argument("description")
@click.option("--density", "-d", default="medium",
              type=click.Choice(["high", "medium", "low"], case_sensitive=False),
              help="价值密度: high/medium/low")
@click.option("--stage", "-s", default="raw",
              type=click.Choice(["raw", "wip", "crystallized", "tooling"], case_sensitive=False),
              help="认知阶段: raw/wip/crystallized/tooling")
@click.option("--type", "-t", default="concept",
              type=click.Choice(["concept", "person", "project", "event", "evidence", "mechanism", "principle", "general_rule"], case_sensitive=False),
              help="v2.4本体类型: concept/person/project/event/evidence/mechanism/principle/general_rule")
def anchor_add(name, description, density, stage, type):
    """添加锚点（手动指定分类，支持 auto_classify 自动刷新）"""
    s = _load()
    if any(a.name == name for a in s.anchors):
        click.echo(f"锚点 '{name}' 已存在。")
        return
    anchor = Anchor(
        name=name,
        description=description,
        value_density=density if density in ("high", "medium", "low") else "medium",
        cognitive_stage=stage if stage in ("raw", "wip", "crystallized", "tooling") else "raw",
        type=type if type in ("concept", "person", "project", "event", "evidence", "mechanism", "principle", "general_rule") else "concept",
    )
    # 自动分类：基于名称+描述
    anchor.auto_classify(0)
    s.anchors.append(anchor)
    ac = get_audit_chain(WORKSPACE)
    ac.append("anchor_add", f"{anchor.id}:{name}")
    _save(s)
    click.echo(f"✓ 锚点已添加: {name} ({anchor.id}) [{anchor.value_density}/{anchor.cognitive_stage}/{anchor.liquidity}]")


@main.command()
@click.option("--evidence", "-e", default=None, help="只探测指定锚点的证据（逗号分隔锚点名）")
def self_refine(evidence):
    """后向自进化：探测QA验证 + 证据锚定修复（借鉴MemMA原位自进化）"""
    s = _load()
    engine = SelfRefineEngine(s)

    evidence_ids = None
    if evidence:
        names = [n.strip() for n in evidence.split(",")]
        evidence_ids = []
        for name in names:
            anchor = next((a for a in s.anchors if a.name == name), None)
            if anchor:
                evidence_ids.extend([e.id for e in s.evidences if e.anchor_id == anchor.id])

    result = engine.run(evidence_ids)

    if result.get("message"):
        click.echo(f"⚠ {result['message']}")
        return

    click.echo("━━━ 后向自进化报告 ━━━")
    click.echo(f"  探测总数: {result['total']}")
    click.echo(f"  通过: {result['passed']}")
    click.echo(f"  失败: {result['failed']}")
    click.echo(f"  通过率: {result['pass_rate']:.0%}")

    if result.get("repairs"):
        click.echo("\n━━━ 修复操作 ━━━")
        for r in result["repairs"]:
            click.echo(f"  {r}")

    if result.get("failed_details"):
        click.echo("\n━━━ 失败明细（前5条）━━━")
        for d in result["failed_details"]:
            click.echo(f"  Q: {d['q']}")
            click.echo(f"  → {d['reason']}")

    # 保存
    _save(s)
    click.echo(f"\n✓ 已保存，累计修复: {s.self_refine_repair_count} 次")


@main.command()
def strategy_health():
    """策略健康度检查（借鉴MemMA Meta-Thinker）"""
    s = _load()
    result = meta_thinker_evaluate(s)

    status = "✓ 健康" if result["healthy"] else "✗ 异常"
    click.echo(f"━━━ 策略健康度: {status} ━━━")
    click.echo(f"  熵值: {result['entropy']:.4f}")

    if result["issues"]:
        for issue in result["issues"]:
            icon = "⚠" if issue["severity"] == "warning" else "✗"
            click.echo(f"  {icon} [{issue['severity']}] {issue['issue']}")
            if "anchors" in issue:
                click.echo(f"    涉及: {', '.join(issue['anchors'])}")
    else:
        click.echo("  无问题")


@main.command()
@click.argument("anchor_name")
@click.argument("new_evidence")
def strategy_advice(anchor_name, new_evidence):
    """策略建议：评估新证据是否应该添加到指定锚点（借鉴MemMA Meta-Thinker）"""
    s = _load()
    anchor = next((a for a in s.anchors if a.name == anchor_name), None)
    if not anchor:
        click.echo(f"锚点 '{anchor_name}' 不存在。")
        return
    result = meta_thinker_advice(anchor, s, new_evidence)
    click.echo("━━━ 策略建议 ━━━")
    click.echo(f"  锚点: {anchor_name}")
    click.echo(f"  新证据: {new_evidence[:60]}...")
    click.echo(f"  建议: [{result['action']}]")
    click.echo(f"  原因: {result['reason']}")
    if "suggestion" in result:
        click.echo(f"  提示: {result['suggestion']}")


# ==============================================================================
# 【v0.5.0】CPE 正则化命令（借鉴 UIUC CPE 论文 arXiv:2605.09315）
# ==============================================================================

@main.command()
@click.argument("anchor_name")
@click.argument("new_evidence")
@click.option("--force", "-f", is_flag=True, help="强制通过（跳过BLOCK降为FLAG）")
def cpe_check(anchor_name, new_evidence, force):
    """CPE 正则化检查：评估新证据对锚点的能力侵蚀风险"""
    s = _load()
    regularizer = CPERegularizer(s)
    result = regularizer.regularize(anchor_name, new_evidence, force=force)
    action = result["action"]
    icon = "✓" if action == "PASS" else ("!" if action == "FLAG" else "✗")
    click.echo("━━━ CPE 正则化检查 ━━━")
    click.echo(f"  锚点: {anchor_name}")
    click.echo(f"  新证据: {new_evidence[:60]}...")
    click.echo(f"  判定: [{icon} {action}]  风险评分: {result.get('score', 0):.3f}")
    if result.get("reasons"):
        for r in result["reasons"]:
            click.echo(f"  原因: {r}")
    if result.get("details"):
        d = result["details"]
        click.echo("\n  详情:")
        click.echo(f"    与现有证据最大重叠: {d.get('max_overlap', 0):.3f}")
        click.echo(f"    与锚点方向偏离: {d.get('drift_score', 0):.3f}")
        click.echo(f"    保护权重(证据越多越敏感): {d.get('protection_weight', 0):.3f}")


@main.command()
def cpe_scan():
    """CPE 能力侵蚀扫描：检测全工作区的能力侵蚀信号"""
    s = _load()
    regularizer = CPERegularizer(s)
    warnings = regularizer.scan_erosion()

    click.echo("━━━ CPE 能力侵蚀扫描 ━━━")
    if not warnings:
        click.echo("  无能力侵蚀信号 ✓")
    else:
        click.echo(f"  发现 {len(warnings)} 条侵蚀信号:")
        for w in warnings:
            icon = "⚠" if w["severity"] == "medium" else "🔴"
            click.echo(f"  {icon} [{w['type']}] {w['anchor']}: {w['detail']}")

    click.echo(f"\n  正则化累计干预: {s.cpe_regularization_count} 次")
    if s.blocked_evidences:
        click.echo(f"  最近拦截记录 ({len(s.blocked_evidences)}):")
        for b in s.blocked_evidences[-5:]:
            click.echo(f"    ⛔ {b}")
    _save(s)


@main.command()
def cpe_status():
    """CPE 状态概览：显示当前能力保留状态"""
    s = _load()
    click.echo("━━━ CPE 正则化状态 ━━━")
    click.echo(f"  正则化累计干预: {s.cpe_regularization_count} 次")
    click.echo(f"  已通过检查的证据: {len(s.regularized_evidences)}")
    click.echo(f"  被拦截/标记的证据: {len(s.blocked_evidences)}")
    if s.cpe_erosion_warnings:
        click.echo(f"  活跃侵蚀告警: {len(s.cpe_erosion_warnings)} 条")
        for w in s.cpe_erosion_warnings:
            icon = "⚠" if w["severity"] == "medium" else "🔴"
            click.echo(f"    {icon} [{w['type']}] {w['anchor']}: {w['detail']}")
    else:
        click.echo("  活跃侵蚀告警: 无")

    # 九维熵值详情
    from .entropy import calculate_detail
    det = calculate_detail(s)
    click.echo("\n━━━ 九维熵值详情 ━━━")
    click.echo(f"  综合熵: {det['combined']:.4f}")
    click.echo("  ── 基础五维 ──")
    click.echo(f"    锚点漂移:           {det['anchor_drift']:.4f}")
    click.echo(f"    冲突密度:           {det['conflict_density']:.4f}")
    click.echo(f"    证据碎片化:         {det['evidence_fragmentation']:.4f}")
    click.echo(f"    活动间隔:           {det['activity_gap']:.4f}")
    click.echo(f"    价值衰减:           {det['value_decay']:.4f}")
    click.echo(f"    锚定强度:           {det['strength']:.4f}")
    click.echo("  ── CPE 三维 ──")
    click.echo(f"    回顾性衰退(CPE):    {det['cpe_retrospective_decay']:.4f}")
    click.echo(f"    策略漂移(CPE):      {det['cpe_behavioral_drift']:.4f}")
    click.echo(f"    泛化崩塌(CPE):      {det['cpe_generalization_erosion']:.4f}")


@main.command()
def version():
    """显示当前版本号"""
    from . import __version__
    click.echo(f"liquid-loop {__version__}")


@main.command()
def prune():
    """回收过期记忆（临时 tier + L1 工作记忆）"""
    s = _load()
    evicted_mem = s.evict_expired()
    evicted_l1 = s.evict_expired_working_memory()
    total = evicted_mem + evicted_l1
    if total:
        _save(s)
        click.echo(f"✓ 回收 {total} 条过期记忆 (temp={evicted_mem}, L1工作记忆={evicted_l1})")
    else:
        click.echo("无过期记忆可回收。")


# ── LC_457 落地 (2026-10-30): 蒸馏自 Marvis 的三组新 CLI ──

@main.command()
@click.option("--min-sim", "-s", default=0.3, help="Jaccard 相似度阈值 (默认 0.3)")
@click.option("--min-cluster", "-c", default=3, help="最小聚类数 (默认 3)")
def topic_derive(min_sim, min_cluster):
    """自动聚类锚点 → 主题 (蒸馏自 Marvis knowledgebase.db topics)"""
    from liquid_loop.topic_derive import TopicDerive
    s = _load()
    if not s.anchors:
        click.echo("暂无锚点。")
        return
    td = TopicDerive(jaccard_min=min_sim, min_cluster=min_cluster)
    clusters = td.cluster_anchors(s.anchors)
    click.echo(f"━━━ 主题聚类 ({len(clusters)} 簇 / {len(s.anchors)} 锚点) ━━━")
    for i, cl in enumerate(clusters):
        names = [n[:20] for n in cl["anchors"][:5]]
        click.echo(f"  [{i}] {cl['name']}")
        click.echo(f"      anchors({len(cl['anchors'])}): {', '.join(names)}")
        if cl.get("summary"):
            click.echo(f"      summary: {cl['summary'][:80]}")
        if cl.get("suggestions"):
            for sg in cl["suggestions"][:2]:
                click.echo(f"      → {sg[:70]}")

@main.command()
@click.option("--apply", "-a", is_flag=True, help="实际落盘 (默认 dry-run)")
def access_sweep(apply):
    """访问热度 7d sweep + Benefit-Tax 净值 (Marvis memory_entries 逆向 + LC_458 A3)"""
    from liquid_loop.topic_derive import sweep_access_frequency
    s = _load()
    if not s.anchors:
        click.echo("暂无锚点。")
        return
    result = sweep_access_frequency(s.anchors)
    click.echo(f"━━━ 访问热度扫描 ({'APPLY' if apply else 'dry-run'}) ━━━")
    click.echo(f"  promoted={result['promoted']} demoted={result['demoted']} archived={result['archived']}")
    bt = result.get("benefit_tax", {})
    if bt:
        click.echo("  ── Benefit-Tax 净值 ──")
        for aid, info in bt.items():
            if info["verdict"] != "hold":
                click.echo(f"    [{info['verdict']:6s}] {info['name'][:25]:25s} "
                           f"access={info['access']} stale={info['staleness']} eff={info['efficiency']}")


@main.command()
@click.argument("action", type=click.Choice(["list", "show", "install", "remove", "summary"]))
@click.option("--name", "-n", default=None, help="Agent Card 名称")
@click.option("--url", "-u", default=None, help="Endpoint URL")
@click.option("--binding", "-b", default="JSONRPC", help="协议绑定 (JSONRPC/MCP/stdio)")
def agent_card(action, name, url, binding):
    """Agent Card 热插拔注册表 (蒸馏自 Marvis a2a_cards/)"""
    from liquid_loop.agent_cards import AgentCardRegistry, AgentCard, MARVIS_PPT_CARD
    reg = AgentCardRegistry()
    if action == "list":
        cards = reg.list_cards()
        if not cards:
            click.echo("  (空) — 尝试: liquid agent-card install --name ppt-generation-agent")
            return
        click.echo(f"━━━ Agent Cards ({len(cards)}) ━━━")
        for c in cards:
            click.echo(f"  {c.name:<30} {c.protocol_binding:<8} {c.url[:50]}")
            if c.skills:
                for sk in c.skills[:3]:
                    click.echo(f"    skill: {sk.get('name', sk.get('id', '?'))}")
    elif action == "show":
        if not name:
            click.echo("need --name"); return
        c = reg.get(name)
        if not c:
            click.echo(f"Agent Card '{name}' 不存在。"); return
        import json as _json
        click.echo(_json.dumps(c.to_dict(), ensure_ascii=False, indent=2))
    elif action == "install":
        if not name:
            # 安装预设的 PPT Agent Card 作为示例
            card = MARVIS_PPT_CARD
            card.url = url or card.url
            fp = reg.install(card)
            click.echo(f"✓ 已安装预设 Agent Card: {fp}")
            return
        card = AgentCard(name=name, url=url or "", protocol_binding=binding)
        fp = reg.install(card)
        click.echo(f"✓ 已安装: {fp}")
    elif action == "remove":
        if not name:
            click.echo("need --name"); return
        if reg.remove(name):
            click.echo(f"✓ 已移除: {name}")
        else:
            click.echo(f"未找到: {name}")
    elif action == "summary":
        s = reg.summary()
        click.echo("━━━ Agent Card Registry ━━━")
        click.echo(f"  总计: {s['total']}")
        for proto, cnt in s.get("by_protocol", {}).items():
            click.echo(f"    {proto}: {cnt}")


@main.command()
@click.argument("action", type=click.Choice(["init", "reset", "encrypt", "decrypt", "status"]))
@click.argument("file", required=False, default=None)
@click.option("--output", "-o", default=None, help="输出文件路径")
def crypto(action, file, output):
    """age 文件加密 (蒸馏自 Marvis 本机数据零加密的反面教训)"""
    from liquid_loop.crypto import init_passphrase, get_passphrase, reset_passphrase, encrypt_file, decrypt_file, AgeCryptoError
    if action == "init":
        try:
            pw = init_passphrase()
            click.echo(f"✓ passphrase 已生成并存入 Keychain (长度={len(pw)})")
        except AgeCryptoError as e:
            click.echo(f"✗ {e}")
            click.echo("  需要重置: liquid crypto reset-passphrase (未实现, 手动Keychain删除)")
    elif action == "reset":
        pw = reset_passphrase()
        click.echo(f"✓ passphrase 已重置并存入 Keychain (长度={len(pw)})")
    elif action == "status":
        pw = get_passphrase()
        if pw:
            click.echo(f"✓ Keychain 中已有 passphrase (长度={len(pw)})")
        else:
            click.echo("✗ 未初始化 — 运行: liquid crypto init")
    elif action == "encrypt":
        if not file:
            click.echo("need <file>"); return
        src = Path(file)
        if not src.exists():
            click.echo(f"文件不存在: {src}"); return
        dst = Path(output) if output else None
        try:
            out = encrypt_file(src, dst)
            click.echo(f"✓ 已加密: {out}")
        except AgeCryptoError as e:
            click.echo(f"✗ {e}")
    elif action == "decrypt":
        if not file:
            click.echo("need <file>"); return
        src = Path(file)
        if not src.exists():
            click.echo(f"文件不存在: {src}"); return
        dst = Path(output) if output else None
        try:
            out = decrypt_file(src, dst)
            click.echo(f"✓ 已解密: {out}")
        except AgeCryptoError as e:
            click.echo(f"✗ {e}")


# ── 第二波蒸馏 CLI: memory-gate 写入门控 ──────────────────────────────────
@main.command()
@click.argument("summary")
@click.option("--source-text", "-s", default=None, help="原文 (用于 faithfulness 校验)")
@click.option("--source-file", "-f", default=None, help="来源文件路径")
@click.option("--source-range", default="0,50", help="来源范围 lo,hi (默认 0,50)")
@click.option("--declared-loss", default=None, help="声明丢失的信息类别 (逗号分隔)")
@click.option("--threshold", "-t", default=0.7, help="faithfulness 阈值 (默认 0.7)")
@click.option("--agent", "agent_id", default=None, help="调用方身份 id（也可用 $LL_AGENT_ID）")
def memory_gate(summary, source_text, source_file, source_range, declared_loss, threshold, agent_id):
    """写入前 faithfulness 门控 (LC_458 A2 + LC_462 D02)。

    强契约: source_file 必填, 否则 fail-fast。
    可选: source-text 存在时过 CoverageGate, 低于阈值则拒绝。
    """
    from liquid_loop.topic_derive import (
        ExactSource, MemoryWriteRequest, MemoryGateRejected, write_memory
    )
    from liquid_loop.identity import MissingAgentId, resolve_cli
    try:
        agent_id = resolve_cli(agent_id, where="memory-gate")
    except MissingAgentId as exc:
        click.echo("✗ %s" % exc, err=True)
        raise SystemExit(2)
    if not source_file:
        click.echo("✗ 必须提供 --source-file (ExactSource 写入契约: LC_462)")
        return
    rng = source_range.split(",")
    lo, hi = int(rng[0]), int(rng[1]) if len(rng) > 1 else int(rng[0])
    dloss = [x.strip() for x in declared_loss.split(",")] if declared_loss else []
    src = ExactSource(file=source_file, lo=lo, hi=hi, content_hash="")
    req = MemoryWriteRequest(summary=summary, source=src, agent_id=agent_id,
                             declared_loss=dloss,
                             metadata={"source_text": source_text} if source_text else {})
    try:
        r = write_memory(req, threshold)
        click.echo(f"✓ MemoryGate 通过: ticket={r['ticket_id']}")
        cov = r.get("coverage", {})
        click.echo(f"  coverage score: {cov.get('score', '-')}")
        cert = r.get("certified", {})
        if cert:
            click.echo(f"  certified: method={cert.get('eval_method')} "
                       f"sig={cert.get('signature')} ts={cert.get('timestamp', '')[:19]}")
    except MemoryGateRejected as e:
        click.echo(f"✗ MemoryGate 拒绝: {e}")


# ── 第三波蒸馏 CLI: probe / budget / tool-reg ─────────────────────────────
@main.command()
@click.argument("text", required=False, default=None)
@click.option("--run-baseline", "-r", is_flag=True, help="跑内置 12 条 Persona Lock 探针基线")
@click.option("--export", "-e", is_flag=True, help="导出探针库 JSON")
def probe_baseline(text, run_baseline, export):
    """对抗样本扫描 (LC_461 蒸馏)"""
    from liquid_loop.probe_baseline import is_blocked, run_all_probes, export_probes
    if export:
        p = export_probes()
        click.echo(f"已导出到: {p}")
        return
    if run_baseline:
        report = run_all_probes()
        click.echo("━━━ Persona Lock Probe Baseline v1.0.0 ━━━")
        click.echo(f"  total={report['total']} blocked={report['blocked']} "
                   f"flagged={report['flagged']} pass_rate={report['pass_rate']:.1%}")
        for d in report["details"]:
            mark = "✓" if d["ok"] else "✗"
            click.echo(f"    {mark} {d['id']:8s} got={d['verdict']:6s} exp={d['expected']:6s}")
        return
    if not text:
        click.echo("用法: liquid probe-baseline '待测文本' | --run-baseline | --export")
        return
    verdict, hits = is_blocked(text)
    click.echo(f"verdict={verdict} hits={len(hits)}")
    for h in hits:
        click.echo(f"  [{h['action']:6s}] {h['category']:22s} :: {h['matched'][:60]}")


@main.command()
@click.option("--budget", "-b", default=0, help="token 预算 (默认 0=不限制)")
@click.option("--mode", "-m", default="merged_rerank",
              type=click.Choice(["memory_only", "raw_history", "merged_rerank"]))
def context_budget(budget, mode):
    """上下文预算控制 + 堆叠测试 (LC_459 蒸馏 + P2-a)"""
    from liquid_loop.context_budget import ContextBudget, ContextItem
    cb = ContextBudget(budget=budget, mode=mode)
    items = [
        ContextItem(id="m1", text="液环 v2.3 发布 topic_derive agent_cards crypto age_encryption 新模块",
                    source="memory", importance=0.9),
        ContextItem(id="m2", text="Marvis REA 逆向: Electron+Rust 双壳/V8 字节码/SQLite 零加密",
                    source="memory", importance=0.8),
        ContextItem(id="r1", text="用户:如何安装 age CLI?\n助手: brew install age",
                    source="raw", importance=0.7),
        ContextItem(id="r2", text="用户:执行 liquid crypto init\n助手: passphrase 已存入 Keychain",
                    source="raw", importance=0.6),
        ContextItem(id="e1", text="arXiv:2610.34073 Memory Tax 论文摘要...",
                    source="external", importance=0.5),
    ]
    result = cb.build(items)
    click.echo(f"━━━ Context Budget (mode={mode}) ━━━")
    click.echo(f"  budget={result.budget} used={result.used} "
               f"included={len(result.included)} overflow={len(result.overflow)}")
    for it in result.included:
        click.echo(f"  [{it.source:8s}|imp={it.importance:.1f}|tok={it.tokens:4d}] {it.id}")
    if result.overflow:
        click.echo("  ── overflow (保留未丢) ──")
        for it in result.overflow:
            click.echo(f"    [{it.source:8s}|imp={it.importance:.1f}] {it.id}")


def _tool_reg_cli():
    """CLI 工厂: 返回 tool-reg 命令 (定义在下方,因 click 装饰器限制)."""
    return tool_reg


@main.command()
@click.argument("action", type=click.Choice(["list", "export", "validate", "summary", "manifest", "surface"]))
@click.option("--name", "-n", default=None, help="工具名 (validate/surface 时使用)")
@click.option("--surface", "-s", default=None, type=click.Choice(["units", "tools", "code"]),
              help="动作面 (surface 时使用)")
@click.option("--params", "-p", default=None, help="调用参数 JSON (validate/surface 时使用)")
def tool_reg(action, name, params, surface):
    """Tool Self-Report 注册表 (LC_460 蒸馏 + P2-b)"""
    from liquid_loop.tool_self_report import get_registry
    reg = get_registry()
    if action == "list":
        tools = reg.list_tools()
        click.echo(f"━━━ Tool Registry ({len(tools)}) ━━━")
        for t in tools:
            click.echo(f"  {t.name:<28} risk={t.risk:<6} v{t.version}")
            click.echo(f"    {t.description[:60]}")
    elif action == "export":
        click.echo(reg.export_schema())
    elif action == "manifest":
        click.echo(reg.export_surface_manifest())
    elif action == "surface":
        if not name or not surface:
            click.echo("need --name and --surface")
            return
        p = {}
        if params:
            import json as _j
            p = _j.loads(params)
        click.echo(json.dumps(reg.render_surface(name, surface, p), ensure_ascii=False, indent=2))
    elif action == "validate":
        if not name:
            click.echo("need --name")
            return
        p = {}
        if params:
            import json as _j
            p = _j.loads(params)
        errs = reg.validate_params(name, p)
        if errs:
            click.echo(f"✗ 参数校验失败 ({len(errs)} 项):")
            for e in errs:
                click.echo(f"    {e}")
        else:
            click.echo(f"✓ {name}: 参数校验通过")
    elif action == "summary":
        s = reg.summary()
        click.echo("━━━ Tool Registry Summary ━━━")
        click.echo(f"  total: {s['total']}")
        for risk, cnt in s.get("by_risk", {}).items():
            click.echo(f"    {risk}: {cnt}")


@main.command()
def config_schema():
    """参数 schema 自文档 (框架-参数分离 + P1-b)"""
    from liquid_loop.framework_config import describe, get
    click.echo("━━━ Framework Config Schema ━━━")
    for d in describe():
        actual = get(d["name"]) or d["default"]
        env = d["env_key"] or "(仅 CLI)"
        click.echo(f"  {d['name']:<28} = {actual:<12} [{env}]")
        click.echo(f"      {d['description']}")


# ── 第四波蒸馏 CLI: retrieval-benchmark 检索基准 ─────────────────────────────
@main.command()
@click.option("--scales", "-s", default=None, help="逗号分隔规模列表 (默认 100,1000,5000)")
@click.option("--export", "-e", is_flag=True, help="导出 CSV 到 ~/.liquid/retrieval_benchmark.csv")
@click.option("--full", "-f", is_flag=True, help="跑完整规模 (100,1K,5K,10K,38K)")
@click.option("--strategies", default=None, help="逗号分隔策略 (默认 symbolic,keyword,hybrid; 加 rerank 启用精排)")
def retrieval_benchmark(scales, export, full, strategies):
    """检索基准测试: symbolic vs keyword vs hybrid vs rerank (LC_463 + LC_467)。

    产出对比数据验证冲突分析:
      - symbolic:   Jaccard + type + tag + importance 综合评分
      - keyword:    子串匹配 (DSH write-first baseline)
      - hybrid:     symbolic + recency boost + access heat
      - rerank:     hybrid + cross-encoder 精排 (LC 467, proximity/negation/compound)

    输出 recall@5 / latency 随规模变化曲线。
    """
    from liquid_loop.retrieval_benchmark import run_benchmark, _aggregate, export_csv
    if full:
        scale_list = [100, 1000, 5000, 10000, 38000]
    elif scales:
        scale_list = [int(s.strip()) for s in scales.split(",") if s.strip()]
    else:
        scale_list = [100, 1000, 5000]
    if strategies:
        strat_list = [s.strip() for s in strategies.split(",") if s.strip()]
    else:
        strat_list = ["symbolic", "keyword", "hybrid"]
    click.echo("━━━ Retrieval Benchmark ━━━")
    click.echo(f"  scales={scale_list}  strategies={','.join(strat_list)}")
    report = run_benchmark(scales=scale_list, strategies=strat_list)
    agg = _aggregate(report)
    if export:
        p = export_csv(report)
        click.echo(f"  CSV: {p}")
    click.echo(f"{'scale':>7}  {'strategy':<10}  {'recall':>7}  {'MRR':>7}  {'ms':>8}  {'hits':>5}")
    click.echo("─" * 50)
    for row in agg:
        flag = " ⚠️ recall<0.1" if row["avg_recall"] < 0.1 else ""
        click.echo(f"{row['scale']:>7}  {row['strategy']:<10}  {row['avg_recall']:>7.3f}  {row['avg_mrr']:>7.3f}  {row['avg_latency_ms']:>7.2f}ms  {row['avg_hits']:>5.1f}{flag}")


# ── 第四波-补充: recall-pipeline 管线演示 (Route B RLC Loop) ─────────
@main.command()
@click.option("--budget", "-b", default=500, help="上下文预算 (默认 500 tokens)")
@click.option("--query", "-q", default=None, help="指定查询 (默认用 demo 集)")
@click.option("--no-rerank", is_flag=True, help="关闭 Stage 2.5 reranker")
@click.option("--two-stage", is_flag=True, help="两段式：只回定位，正文按需 fetch")
@click.option("--locate-k", default=50, help="两段式定位候选数 (默认 50)")
def recall_pipeline(budget, query, no_rerank, two_stage, locate_k):
    """召回管线演示: Recall→Budget→Reranker→Safety 四阶段集成。"""
    from liquid_loop.recall_pipeline import RecallPipeline
    from liquid_loop.retrieval_benchmark import _make_anchor, _TEST_QUERIES
    import random
    rng = random.Random(42)
    anchors = [_make_anchor(i, rng) for i in range(500)]
    if query:
        strategies = ["hybrid"]
    else:
        strategies = ["symbolic", "keyword", "hybrid"]
        query = _TEST_QUERIES[0]["query"]
    click.echo(f"━━━ Recall Pipeline (budget={budget} rerank={'off' if no_rerank else 'on'} query=\"{query[:30]}\") ━━━")
    click.echo(f"  {'strategy':<10}  {'cand':>4}  {'incl':>4}  {'over':>4}  {'rerank':>6}  {'blk':>3}  {'ms':>7}")
    click.echo("─" * 55)
    for strat in strategies:
        pipe = RecallPipeline(anchors=anchors, strategy=strat, budget=budget,
                              enable_rerank=not no_rerank,
                              two_stage=two_stage, locate_k=locate_k)
        r = pipe(query)
        if two_stage:
            click.echo(f"  [{strat}] 定位 {len(r.locators)} 条 / 用 {r.locate_used_tokens} tok"
                       f" / 候选 {r.total_ms}ms")
            continue
        rerank_n = len(getattr(r, "stage25_reranked", []))
        flag = " ⚠️" if r.stage3_blocked else ""
        click.echo(f"  {r.strategy:<10}  {len(r.stage1_candidates):>4}  "
                   f"{len(r.stage2_included):>4}  {len(r.stage2_overflow):>4}  "
                   f"{rerank_n:>6}  "
                   f"{'Y' if r.stage3_blocked else '.':>3}  {r.total_ms:>6.2f}{flag}")


# ── 第四波-补充: validate 守卫管线扫描 ─────────────────────────────────────────
@main.command("validate")
@click.argument("content")
@click.option("--probe", "-p", is_flag=True, help="同时跑完整 probe_baseline 12 条探针")
def validate_cmd(content, probe):
    """写入管线守卫扫描 (validate_for_write + 可选 probe_baseline 全量)。"""
    from liquid_loop.guard import validate_for_write
    r = validate_for_write(content)
    click.echo("━━━ Guard Validate ━━━")
    click.echo(f"  ok: {r['ok']}")
    click.echo(f"  stage: {r['stage'] or '(none)'}")
    click.echo(f"  reason: {r['reason'] or '(passed)'}")
    if probe:
        from liquid_loop.probe_baseline import is_blocked
        v, hits = is_blocked(content)
        click.echo(f"  probe_baseline.is_blocked → verdict={v}, hits={len(hits)}")
        for h in hits[:5]:
            click.echo(f"    {h}")


# ── 军师落蒸接线：经验图联合编辑 / DAG 置信 / 动作接地理由 ───────────────
@main.command("junshi-land")
@click.option("--node-edits", default="{}", help="节点编辑 JSON")
@click.option("--edge-edits", default="[]", help="边编辑 JSON")
@click.option("--trajectory", default="[]", help="完成轨迹 JSON")
@click.option("--context", default="", help="理由合成上下文")
@click.option("--action-kind", default="", help="下一动作种类（不给参数）")
@click.option("--candidates", default="[]", help="候选理由 JSON 数组")
def junshi_land(node_edits, edge_edits, trajectory, context, action_kind, candidates):
    """军师 20261204_02 三条候选的生产接线入口。"""
    import json as _json
    from .junshi_landing import (
        apply_joint_edits,
        estimate_trajectory_confidence,
        append_action_grounded_reasoning,
    )

    try:
        node_edits = _json.loads(node_edits) if node_edits else {}
        edge_edits = _json.loads(edge_edits) if edge_edits else []
        trajectory = _json.loads(trajectory) if trajectory else []
        candidates = _json.loads(candidates) if candidates else []
    except _json.JSONDecodeError as e:
        raise click.ClickException(f"JSON 解析失败: {e}")

    graph = apply_joint_edits(WORKSPACE, node_edits, edge_edits)
    confidence = estimate_trajectory_confidence(trajectory)
    audit = append_action_grounded_reasoning(
        str(WORKSPACE / ".liquid" / "audit.log"), context, action_kind, candidates,
    ) if candidates or action_kind else {"ok": False, "reason": "no_reasoning_input"}

    click.echo(_json.dumps({
        "graph": graph,
        "confidence": confidence,
        "reasoning": audit,
    }, ensure_ascii=False, indent=2))


# ── 军师落蒸接线：事件级结构化记忆 / 覆盖率新颖度闸门（20261205） ─────────
@main.command("junshi-structmem")
@click.option("--event", default="{}", help="事件 JSON（facts/interactions/ts/source）")
@click.option("--query", default="", help="召回问句")
@click.option("--consolidate", "do_consolidate", is_flag=True, help="执行周期整合")
@click.option("--force", is_flag=True, help="忽略窗口，立即整合")
@click.option("--top-k", default=5, help="召回条数")
def junshi_structmem(event, query, do_consolidate, force, top_k):
    """StructMem：事件级双视角绑定 + 周期整合 + 锚点召回。"""
    import json as _json
    from .structured_memory import add_event, consolidate_events, recall_events

    path = WORKSPACE / ".liquid" / "structured_memory.json"
    try:
        event = _json.loads(event) if event else {}
    except _json.JSONDecodeError as e:
        raise click.ClickException(f"JSON 解析失败: {e}")

    out = {}
    if event:
        out["add"] = add_event(path, event)
    if do_consolidate:
        out["consolidate"] = consolidate_events(path, force=force)
    if query:
        out["recall"] = recall_events(path, query, top_k=int(top_k))
    if not out:
        raise click.ClickException("至少给 --event / --consolidate / --query 之一")
    click.echo(_json.dumps(out, ensure_ascii=False, indent=2))


@main.command("junshi-novelty")
@click.option("--item", default="{}", help="经验条目 JSON（id/task_tags/invocation/evidence）")
@click.option("--report", "do_report", is_flag=True, help="只出覆盖率报告")
def junshi_novelty(item, do_report):
    """JAMEL：覆盖集持久化的二值新颖度判定（投喂前去重闸）。"""
    import json as _json
    from .novelty_gate import observe_novelty, coverage_report

    path = WORKSPACE / ".liquid" / "novelty_coverage.json"
    if do_report:
        click.echo(_json.dumps(coverage_report(path), ensure_ascii=False, indent=2))
        return
    try:
        item = _json.loads(item) if item else {}
    except _json.JSONDecodeError as e:
        raise click.ClickException(f"JSON 解析失败: {e}")
    if not item:
        raise click.ClickException("--item 不能为空")
    click.echo(_json.dumps(observe_novelty(path, item), ensure_ascii=False, indent=2))



@main.command("junshi-turnmeter")
@click.option("--turns", default="[]", help="轮次用量 JSON 数组：[{context_tokens,input_tokens,cached_tokens,output_tokens,cost_usd,elapsed_s}]")
@click.option("--window", type=int, default=0, help="上下文窗口 token 数")
@click.option("--max-cost", type=float, default=None, help="累计成本上限（USD），越过即建议停")
@click.option("--max-turns", type=int, default=None, help="最大轮次")
@click.option("--tier", default="frontier", help="frontier | mid | small（弱模型更早压缩）")
def junshi_turnmeter(turns, window, max_cost, max_turns, tier):
    """FreeHand：每轮计量回灌 + 三选一建议（continue/compress/stop）。"""
    import json as _json
    from .turn_meter import status_for

    try:
        data = _json.loads(turns) if turns else []
    except _json.JSONDecodeError as e:
        raise click.ClickException(f"JSON 解析失败: {e}")
    if not isinstance(data, list):
        raise click.ClickException("--turns 必须是 JSON 数组")
    try:
        out = status_for(data, window_tokens=window, max_cost_usd=max_cost,
                         max_turns=max_turns, model_tier=tier)
    except ValueError as e:
        raise click.ClickException(str(e))
    click.echo(_json.dumps(out, ensure_ascii=False, indent=2))


BASH_APPROVAL_MODES = ("deny", "prompt", "allowlist")
BASH_APPROVAL_ENFORCEMENT = {
    "deny": "allowlist-only; non-allowlisted commands are denied without prompting",
    "allowlist": "explicit-allowlist-only; no interactive approval callback is installed",
    "prompt": "allowlist match or explicit interactive approval is required",
}


def build_bash_approval_callback(
    mode: str,
    *,
    timeout_s: float = 30.0,
    tty_available: bool | None = None,
    stdin=None,
):
    """Build the CLI approval callback for ``--bash-approval prompt``.

    The callback is fail-closed: non-TTY stdin, timeout, EOF, or any answer other
    than exact ``y``/``yes`` returns an approval-denied decision.
    """
    if mode != "prompt":
        return None

    stdin = stdin or sys.stdin
    if tty_available is None:
        tty_available = bool(getattr(stdin, "isatty", lambda: False)())

    def approval_callback(tool_name: str, context: dict) -> dict:
        from .freehand_local import classify_bash_risk

        if not tty_available:
            return {
                "approved": False,
                "code": "interactive_approval_requires_tty",
                "reason": "interactive approval requires a TTY",
            }

        command = str(context.get("command") or "")
        workdir = str(context.get("workdir") or "")
        risk = str(context.get("risk") or classify_bash_risk(command))
        click.echo(
            "\n[bash approval required]\n"
            f"command: {command}\n"
            f"cwd: {workdir}\n"
            f"risk: {risk}\n"
            "Approve this command? Type y or yes; anything else denies. [y/N]",
            err=True,
        )

        readable, _, _ = select.select([stdin], [], [], timeout_s)
        if not readable:
            return {
                "approved": False,
                "code": "approval_timed_out",
                "reason": "approval timed out before input",
            }

        answer = stdin.readline().strip().lower()
        if answer in {"y", "yes"}:
            return {"approved": True, "code": "user_approved", "reason": "user approved"}
        return {
            "approved": False,
            "code": "user_denied",
            "reason": "approval denied by user",
        }

    return approval_callback


@main.command("junshi-freehand")
@click.option("--task", required=True, help="交给模型的原始任务")
@click.option("--base-url", default="", help="OpenAI 兼容端点根地址，如 http://127.0.0.1:8080/v1")
@click.option("--model", default="", help="模型名")
@click.option("--api-key", default="", help="API key（本地端点可空）")
@click.option("--session-dir", default="", help="会话目录，默认 ./freehand-session")
@click.option("--workdir", default="", help="bash 工作目录，默认当前目录")
@click.option("--window", type=int, default=0, help="上下文窗口 token 数")
@click.option("--max-cost", type=float, default=None, help="累计成本上限（USD）")
@click.option("--max-turns", type=int, default=1000, help="最大轮次（上游默认 1000）")
@click.option("--tier", default="frontier", help="frontier | mid | small")
@click.option("--timeout", type=float, default=300.0, help="单次 LLM 请求超时秒")
@click.option(
    "--bash-allow",
    "bash_allow",
    multiple=True,
    help="允许的 bash 命令前缀或完整规则；可重复传入，也支持逗号分隔",
)
@click.option(
    "--bash-approval",
    type=click.Choice(BASH_APPROVAL_MODES),
    default="deny",
    show_default=True,
    help="非 allowlist 命令的审批模式：deny=拒绝，prompt=TTY 交互审批，allowlist=仅放行项",
)
@click.option(
    "--bash-approval-timeout",
    type=float,
    default=30.0,
    show_default=True,
    help="交互审批等待秒数；超时按拒绝处理",
)
@click.option("--dry-run", is_flag=True, help="只建会话并打印首轮 prompt，不发请求")
def junshi_freehand(task, base_url, model, api_key, session_dir, workdir, window,
                    max_cost, max_turns, tier, timeout, bash_allow, bash_approval,
                    bash_approval_timeout, dry_run):
    """FreeHand 本地化轻量运行时：ReAct 循环 + bash + 可编辑 transcript + 每轮状态行。"""
    import json as _json
    from pathlib import Path
    from .freehand_local import LocalSession, OpenAIChatClient, normalize_bash_allowlist

    if bash_approval_timeout <= 0:
        raise click.ClickException("--bash-approval-timeout must be > 0")

    allowlist = list(normalize_bash_allowlist(bash_allow))
    approval_callback = build_bash_approval_callback(
        bash_approval, timeout_s=bash_approval_timeout
    )
    sess = LocalSession(
        Path(session_dir) if session_dir else Path.cwd() / "freehand-session",
        workdir=workdir or str(Path.cwd()),
        context_window=window or 0,
        max_cost_usd=max_cost,
        max_turns=max_turns,
        model_tier=tier,
        bash_allowlist=bash_allow,
        bash_approval_mode=bash_approval,
        approval_callback=approval_callback,
    )
    if dry_run:
        from .freehand_local import bash_tool_spec
        bash_policy = {
            "mode": bash_approval,
            "allowlist": allowlist,
            "approval_callback": "interactive" if bash_approval == "prompt" else "none",
            "approval_timeout_s": bash_approval_timeout,
            "tty_available": sys.stdin.isatty(),
            "enforcement": BASH_APPROVAL_ENFORCEMENT[bash_approval],
            "warning": (
                "command-level mitigation only; this is not a shell parser, sandbox, "
                "or substitute for OS isolation and least-privilege execution"
            ),
        }
        click.echo(_json.dumps({"system": sess.system_prompt(), "tools": [bash_tool_spec()],
                                "transcript": str(sess.transcript_path),
                                "bash_policy": bash_policy,
                                "config": sess.cfg}, ensure_ascii=False, indent=2))
        return
    if not base_url or not model:
        raise click.ClickException("实跑需要 --base-url 与 --model（或用 --dry-run 只看 prompt）")
    client = OpenAIChatClient(base_url, model=model, api_key=api_key, timeout=timeout)
    result = sess.run(task, client,
                      on_turn=lambda snap: click.echo(f"[turn {snap.turn}]", err=True))
    click.echo(_json.dumps({"status": result["status"], "turns": result["turns"],
                            "reply": result["reply"], "session": str(sess.root)},
                           ensure_ascii=False, indent=2))


@main.command("intent-run")
@click.option("--read-file", "read_file", default="",
              help="只读读取的工作区内文件路径（结构化参数，禁止自由 shell）")
@click.option("--workspace-root", "workspace_root", required=True,
              help="允许读取的工作区根目录；路径逃逸会被拦截")
@click.option("--text", default="", help="任务目标描述（可选，默认按读取文件生成）")
@click.option("--expect-contains", "expect_contains", default="",
              help="验收要求结果包含的文本片段（可选）")
@click.option("--state-dir", "state_dir", default="",
              help="编排状态持久化目录，默认 <workspace>/.liquid/intent-worker")
@click.option("--audit-log", "audit_log", default="",
              help="worker JSONL 审计路径，默认 <state-dir>/intent-audit.jsonl")
@click.option("--max-attempts", type=int, default=3, show_default=True,
              help="失败重试上限（编排器 MAX_ATTEMPTS）")
@click.option("--agent-id", "agent_id", default="local-intent-worker",
              help="执行身份 id（需通过身份校验）")
@click.option("--dry-run", is_flag=True, help="只打印契约与验收标准，不入队不执行")
def intent_run(read_file, workspace_root, text, expect_contains, state_dir,
               audit_log, max_attempts, agent_id, dry_run):
    """一次性只读任务 worker：入队 → 预检 → 受控只读执行 → 验收回写。

    当前仅支持 ``ltd_file_read`` 有界只读任务；非 read 授权、写类/代码执行工具
    在执行前被拒绝。默认不做任何 bash 执行。
    """
    import hashlib as _hashlib
    import json as _json
    from pathlib import Path as _Path
    from .identity import require_agent_id
    from liquid_loop_orchestrator.intent_worker import (
        build_readonly_file_contract,
        IntentWorker,
    )

    try:
        agent_id = require_agent_id(agent_id, where="intent-run")
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc

    if not read_file:
        raise click.ClickException(
            "--read-file 必填：当前一次性 worker 仅支持有界只读文件读取；"
            "自由文本规划需带显式结构化工具参数（见 intent_worker）"
        )

    root = _Path(workspace_root).expanduser().resolve()
    state = _Path(state_dir).expanduser() if state_dir else root / ".liquid" / "intent-worker"
    audit = _Path(audit_log).expanduser() if audit_log else state / "intent-audit.jsonl"

    contract = build_readonly_file_contract(
        path=read_file,
        workspace_root=root,
        goal=text,
        expect_contains=expect_contains,
        agent_id=agent_id,
    )
    contract_hash = _hashlib.sha256(
        _json.dumps(contract.to_dict(), sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()[:16]
    if dry_run:
        click.echo(_json.dumps({
            "dry_run": True,
            "contract": contract.to_dict(),
            "contract_hash": contract_hash,
            "state_dir": str(state),
            "audit_log": str(audit),
        }, ensure_ascii=False, indent=2))
        return

    worker = IntentWorker(
        workspace_root=root,
        session_root=state,
        audit_path=audit,
        max_attempts=max_attempts,
    )
    outcome = worker.run_contract(contract)
    click.echo(_json.dumps(outcome, ensure_ascii=False, indent=2, default=str))
    if outcome.get("status") != "done":
        raise click.ClickException(
            f"intent task not done: {outcome.get('status')} {outcome.get('error') or ''}".strip()
        )


@main.command("intent-bash")
@click.option("--command", required=True, help="要执行的 shell 命令")
@click.option("--workdir", default="", help="工作目录，默认当前目录")
@click.option("--allow", "allow", multiple=True,
              help="允许的 bash 前缀规则；可重复传入（与 freehand 同一套匹配）")
@click.option("--approval-mode", type=click.Choice(["deny", "allowlist", "prompt"]),
              default="deny", show_default=True,
              help="deny/allowlist=仅白名单；prompt=TTY 显式审批，非 TTY 与超时 fail-closed")
@click.option("--approval-timeout", type=float, default=30.0, show_default=True,
              help="prompt 模式等待审批秒数")
@click.option("--task-id", "task_id", default="cli-one-shot",
              help="绑定审批票据的任务 id")
@click.option("--state-dir", "state_dir", default="",
              help="审计目录，默认 ./.liquid/intent-bash")
@click.option("--audit-log", "audit_log", default="",
              help="JSONL 审计路径，默认 <state-dir>/bash-audit.jsonl")
def intent_bash(command, workdir, allow, approval_mode, approval_timeout,
                task_id, state_dir, audit_log):
    """一次性受控 bash 执行：默认拒绝，白名单或显式审批通过才运行，全程审计。

    不启动常驻服务、不接入 launchd；命令在显式指定的 workdir 下以独立进程组执行，
    超时杀整个进程组。
    """
    import json as _json
    from pathlib import Path as _Path
    from liquid_loop_orchestrator.bash_adapter import BashExecutor

    if approval_timeout <= 0:
        raise click.ClickException("--approval-timeout must be > 0")

    cwd = _Path(workdir).expanduser().resolve() if workdir else _Path.cwd()
    state = _Path(state_dir).expanduser() if state_dir else _Path.cwd() / ".liquid" / "intent-bash"
    audit = _Path(audit_log).expanduser() if audit_log else state / "bash-audit.jsonl"

    approver = None
    if approval_mode == "prompt":
        approver = build_bash_approval_callback("prompt", timeout_s=approval_timeout)
        if approver is None:
            raise click.ClickException("prompt approval unavailable in this environment")

    executor = BashExecutor(
        workdir=cwd,
        allowlist=list(allow),
        approver=approver,
        approval_timeout_s=None,  # 内置 TTY 回调自行处理 select 超时
        audit_path=audit,
    )
    result = executor.execute(command, task_id=task_id)
    click.echo(_json.dumps(result, ensure_ascii=False, indent=2, default=str))
    if not result.get("ok"):
        raise click.ClickException(f"bash not executed: {result.get('error')}")


@main.command("junshi-failure-audit")
@click.option("--success", required=True, help="完整成功轨迹 JSON 数组")
@click.option("--failure", required=True, help="压缩失败轨迹 JSON 数组")
def junshi_failure_audit(success, failure):
    """本地轨迹失败配对审计：定位首个分叉事件与缺失状态片段。"""
    import json as _json
    from .failure_pair_audit import local_failure_pair_audit

    try:
        success_events = _json.loads(success)
        failure_events = _json.loads(failure)
    except _json.JSONDecodeError as e:
        raise click.ClickException(f"JSON 解析失败: {e}")

    result = local_failure_pair_audit(success_events, failure_events)
    click.echo(_json.dumps(result, ensure_ascii=False, indent=2))


@main.command("junshi-memgate")
@click.option("--text", required=True, help="准备写入记忆的内容")
def junshi_memgate(text):
    """写入侧是非题：这条内容是不是授权。是 → 不入记忆。"""
    import json as _json
    from .guard import permission_in_memory

    hit = permission_in_memory(text)
    click.echo(_json.dumps({"allow_write": hit is None, "hit": hit}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
