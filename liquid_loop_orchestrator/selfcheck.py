"""N1–N7 组件单元自检：标准库 + 本包组件的可运行验证。

## 输入 / 输出槽位
- 运行方式：仓库根目录执行 ``python3 -m liquid_loop_orchestrator.selfcheck``。
- 输出：全部断言通过 → exit 0；任一失败 → 打印明细并 exit 1。

## 现行判定条件
- 仅标准库 + liquid_loop 现有模块 + 本包组件；无外部依赖。

## 历史与边界依据
- 自检覆盖 7 缺口组件可运行性，不等同于线上质量评估。
"""
from __future__ import annotations

import sys

from liquid_loop.auction_route import Bid
from liquid_loop.workspace import WorkspaceState

from liquid_loop_orchestrator.contract import TaskContract, validate_contract
from liquid_loop_orchestrator.safety import SafetyBrake
from liquid_loop_orchestrator.load_controller import LoadController
from liquid_loop_orchestrator.sdd import SddDrive, SddStage
from liquid_loop_orchestrator.acceptance import AcceptanceGate
from liquid_loop_orchestrator.memory_action import MemoryActionDispatcher
from liquid_loop_orchestrator.orchestrator import OrchestratorCore
from liquid_loop_orchestrator.intent_plan import plan as intent_plan


def _fresh_state() -> WorkspaceState:
    st = WorkspaceState()
    st.add_anchor("consolidate_anchor", "自检锚点")
    st.add_anchor("conflict_anchor", "反证锚点")
    return st


def main() -> int:
    fails: list[str] = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        tag = "PASS" if cond else "FAIL"
        print(f"[{tag}] {name}" + (f" — {detail}" if detail else ""))
        if not cond:
            fails.append(name)

    # ── N2 任务契约校验器 ────────────────────────────────────────
    good = TaskContract(
        goal="梳理 X 目录并生成报告",
        inputs=["/tmp/x"],
        boundaries=["不删除文件"],
        acceptance=["contains:报告", "length>=10"],
        stop=["命中'删除'即停止"],
    )
    check("N2 合法契约通过", validate_contract(good).ok)
    bad = TaskContract(goal="", boundaries=["删除旧文件"], acceptance=[], stop=[])
    r2 = validate_contract(bad)
    check("N2 缺 goal 拒绝", (not r2.ok) and "goal" in r2.missing)
    check("N2 副作用未声明拦截", "删除" in r2.uncovered_side_effects)
    kind_bad = TaskContract(goal="g", inputs=[], boundaries=["只读"], acceptance=[], stop=[], boundary_kind=["capability", "tool"])
    check("N2 边界标签数量不匹配", "boundary_kind" in (",".join(validate_contract(kind_bad).boundary_errors)))

    # ── N4 安全刹车装配 ──────────────────────────────────────────
    sb = SafetyBrake()
    e1 = sb.check(confidence=0.3, irreversible=False, over_budget=False)
    check("N4 低置信升级", e1.escalate and "low_confidence" in e1.redlines, e1.detail)
    e2 = sb.check(confidence=0.9, irreversible=True, over_budget=False)
    check("N4 不可逆升级", e2.escalate and "irreversible" in e2.redlines)
    e3 = sb.check(confidence=0.9, irreversible=False, over_budget=True)
    check("N4 超预算升级", e3.escalate and "over_budget" in e3.redlines)
    e4 = sb.check(confidence=0.9, irreversible=False, over_budget=False)
    check("N4 安全态不升级", not e4.escalate)
    sb.declare_capability("delete_file", risk="high")
    check("N4 高风险能力需确认", sb.requires_confirm("delete_file"))

    # ── N5 负载切换控制器 ────────────────────────────────────────
    lc = LoadController(load=0.2)
    check("N5 低载冗余模式", lc.mode() == "redundant_verify")
    lc.set_load(0.8)
    check("N5 高载分工模式", lc.mode() == "specialized_capacity")
    bids = [
        Bid(agent_id="a", declared_capability="search", confidence=0.8, bid_value=1.0),
        Bid(agent_id="b", declared_capability="search", confidence=0.9, bid_value=0.5),
    ]
    dec = lc.route({"difficulty": 3.0, "required_capability": "search"}, bids)
    check("N5 拍卖胜出最高价", dec.winner == "a", dec.rationale)
    dec2 = lc.route({"difficulty": 1.0}, [])
    check("N5 空出价 fail-open 悬空", dec2.winner is None)
    rec, meta = lc.recall("测试", ["候选一", "候选二"], k=2, redundancy=1)
    check("N5 RAID 检索可运行", isinstance(rec, list), str(meta.get("mode", "?")))

    # ── N3 SDD 状态机 ────────────────────────────────────────────
    sdd = SddDrive(task_id="t1")
    check("N3 初始阶段 INQUIRE", sdd.stage == SddStage.INQUIRE)
    check("N3 INQUIRE→SPEC 推进", sdd.advance(SddStage.SPEC) and sdd.stage == SddStage.SPEC)
    check("N3 未确认 spec 不可进 DESIGN", not sdd.advance(SddStage.DESIGN))
    sdd.add_spec_chunk("需求一：只读盘点")
    sdd.add_spec_chunk("需求二：输出报告")
    check("N3 spec 自动确认回调缺省未确认", not sdd.all_spec_confirmed())
    sdd2 = SddDrive(task_id="t2", confirm_cb=lambda text: True)
    sdd2.advance(SddStage.SPEC)
    sdd2.add_spec_chunk("需求一")
    check("N3 spec 确认后进入 DESIGN", sdd2.all_spec_confirmed() and sdd2.advance(SddStage.DESIGN))
    sdd2.set_design("设计方案", signed=True)
    check("N3 设计签字后进入 PLAN", sdd2.advance(SddStage.PLAN))
    check("N3 非法跳跃拒绝", not sdd2.advance(SddStage.REVIEW))
    sdd2.set_plan("执行计划", acceptance=["contains:完成"])
    sdd2.advance(SddStage.EXECUTE)
    sdd2.add_result("agent-a", "已完成")
    sdd2.advance(SddStage.REVIEW)
    check("N3 六阶段推进至 REVIEW", sdd2.stage == SddStage.REVIEW)
    snap = sdd2.snapshot()
    restored = SddDrive.restore(snap)
    check("N3 快照恢复", restored.stage == SddStage.REVIEW and restored.task_id == "t2")

    # ── N6 验收门 ────────────────────────────────────────────────
    ag = AcceptanceGate()
    rep = ag.check(["contains:报告", "length>=5"], "这是一份报告内容")
    check("N6 验收通过", rep.passed, str(rep.checks))
    rep2 = ag.check(["contains:报告"], "没有")
    check("N6 验收失败", not rep2.passed)
    rep3 = ag.check([], "任意结果")
    check("N6 空验收默认通过", rep3.passed)
    c = ag.consensus(["方案A", "方案A", "方案B"])
    check("N6 共识多数投票", isinstance(c.get("consensus"), tuple) and c["consensus"][0] == "方案A", str(c))
    c2 = ag.consensus([])
    check("N6 空答案 fail-open", c2.get("mode") == "fail_open")

    # ── N7 memory_action 薄封装 ──────────────────────────────────
    st = _fresh_state()
    mad = MemoryActionDispatcher(state=st)
    ra = mad.dispatch("consolidate", content="关键证据甲", agent_id="selfcheck", anchor="consolidate_anchor")
    check("N7 consolidate 成功", ra.ok and ra.result.get("crystallized") is True, str(ra))
    rb = mad.dispatch("corrupt", content="反证乙", agent_id="selfcheck", anchor="conflict_anchor")
    check("N7 corrupt 反证轨", rb.ok and rb.result.get("contradiction_tracked") is True, str(rb))
    rm = mad.dispatch("merge", threshold=0.9, dry_run=True)
    check("N7 merge 调用成功", rm.ok, str(rm))
    rk = mad.dispatch("attention", query="关键证据", agent_id="selfcheck", top_k=3)
    check("N7 attention 召回成功", rk.ok, str(rk.result if rk.ok else rk.error))
    ru = mad.dispatch("unknown_action")
    check("N7 未知动作 fail-open", (not ru.ok) and ru.fallback)

    # ── N8 意图规划器（L1 前置路由）───────────────────────────────
    ip = intent_plan(
        "调研这份论文并汇总",
        cards=[{"agent_id": "doubao", "capabilities": ["junshi-research"], "trust_level": 2}],
        agent_id="selfcheck",
    )
    check("N8 规划产出契约", ip.contract is not None and bool(ip.contract.metadata.get("required_capability")))
    check("N8 默认验收标准已生成", bool(ip.contract.acceptance))
    check("N8 授权级别合法", ip.auth_level in ("read", "local-write", "irreversible", "external"))
    check("N8 回退路径合法", ip.fallback in ("main_direct", "clarify", "delegate"))
    ip_risky = intent_plan("删除旧记忆条目", cards=[], agent_id="selfcheck")
    check("N8 不可逆动作须澄清", ip_risky.auth_level == "irreversible" and ip_risky.needs_clarification)
    check("N8 副作用停止条件已声明", bool(ip_risky.contract.stop))
    oc_plan = OrchestratorCore()
    tp = oc_plan.enqueue_plan(ip)
    check("N8 规划入队簿记", tp.decision.get("intent", {}).get("capability") == ip.capability)
    check("N8 澄清态不自动派发", tp.status in ("pending", "awaiting_confirm"))

    # ── N1 编排核心 ──────────────────────────────────────────────
    oc = OrchestratorCore()
    ctr = TaskContract(
        goal="搜索并汇总报告",
        inputs=["/tmp"],
        boundaries=["只读"],
        acceptance=["contains:报告"],
        stop=["发现付款即停止"],
    )
    t = oc.enqueue(ctr)
    check("N1 入队 pending", t.status == "pending")
    check("N1 中央 assessor 难度>0", t.difficulty > 0, f"difficulty={t.difficulty}")
    oc.set_bid_provider(lambda task: [Bid(agent_id="agent-a", declared_capability="search", confidence=0.9, bid_value=1.0)])
    oc.dispatch(t.task_id)
    tt = oc.get(t.task_id)
    check("N1 拍卖派发 assigned", tt is not None and tt.status == "assigned" and tt.assignee == "agent-a",
          tt.decision.get("route", {}).get("rationale", ""))
    oc.complete(t.task_id, "完整报告已生成")
    check("N1 验收完成 done", oc.get(t.task_id).status == "done")
    # 副作用契约预检 → awaiting_confirm
    risky = TaskContract(goal="清理下载目录旧文件", inputs=["/tmp/dl"], boundaries=["删除旧文件"], acceptance=["contains:完成"], stop=[])
    tr = oc.enqueue(risky)
    esc = oc.precheck(tr.task_id)
    check("N1 副作用契约预检升级", esc.escalate and oc.get(tr.task_id).status == "awaiting_confirm",
          f"redlines={esc.redlines}")
    # 空出价 fail-open 失败态
    t2 = oc.enqueue(TaskContract(goal="任务B", inputs=[], boundaries=[], acceptance=["contains:OK"], stop=[]))
    oc.set_bid_provider(lambda task: [])
    oc.dispatch(t2.task_id)
    check("N1 空出价 fail-open 失败态", oc.get(t2.task_id).status == "failed")
    # 验收失败 → retry 重拍卖
    t3 = oc.enqueue(TaskContract(goal="任务C", inputs=[], boundaries=[], acceptance=["contains:OK"], stop=[]))
    oc.set_bid_provider(lambda task: [Bid(agent_id="agent-c", declared_capability="", confidence=0.9, bid_value=1.0)])
    oc.dispatch(t3.task_id)
    oc.complete(t3.task_id, "不满足的结果")
    check("N1 验收失败 failed", oc.get(t3.task_id).status == "failed")
    oc.retry(t3.task_id)
    check("N1 失败重拍卖 attempt 递增", oc.get(t3.task_id).attempt == 2, f"attempt={oc.get(t3.task_id).attempt}")

    print()
    if fails:
        print(f"SELFCKECK FAILED: {len(fails)} 项失败 -> {fails}")
        return 1
    print("SELFCKECK ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
