# 意图编排与军师台账技术地图（宏观 → 微观）

更新时间：2026-12-17。代码基线：`liquidloop-core/`（全量回归 837 passed / 22 skipped / 4 xfailed / 0 failed）与 `/Volumes/Fishbook/液环/junshi/`（registry 闸门 7 passed，dual / report 对账 issues=0）。

## 0. 结论先行

更合理的编排不是让子代理直接进入主会话抢话、自己判断意图；而是：

1. **L0 主会话**持有唯一对话状态、上下文快照和用户可见回复入口。
2. **L1 意图侧车**把一句话映射成 `IntentPlan`：意图标签、能力、授权级别、候选出价、澄清判定、`TaskContract`。侧车无副作用，不写记忆、不聊天。
3. **L2 编排/执行代理**只接收有界 `TaskContract`；能力不符、契约无效或需要确认时，返回 blocked / awaiting_confirm，由 L0 重新规划。
4. **军师台账与闸门层**负责报告、registry、wire/ab/recall/closure 验收；它是证据与账本层，不替代运行时编排。

子代理若承担意图识别，应作为 L1 可调用的无状态分类 worker：只回传标签、置信度、概率分布和理由；策略、授权、契约生成仍由 `intent_plan.py` 收口。

## 1. 分层架构

### L0 主会话层

**职责**

- 维护当前用户语句、pending 开放任务、最近上下文。
- 决定是否直接回答、澄清、委派或交回主会话重试。
- 所有用户可见回复只从 L0 出口产生。

**上下文边界**

- `intent_plan._context_snapshot(context)` 只抽取：`target`（首个 pending）、`pending` 前三项、最近一条 `turns.text` 前 120 字。
- 不把完整历史、个人文件或无关会话塞进执行代理。

### L1 意图规划侧车

**模块**：`liquid_loop_orchestrator/intent_plan.py`

| 微观对象 | 职责 | 输出/字段 |
|---|---|---|
| `classify_turn(text, matcher, context)` | 意图分类；pending 上下文先识别 continue / confirm / expand，再交语义分类或规则兜底 | `(label, confidence, probs)` |
| `_refine_capability(text, context_target, base)` | 按当前语句与 pending 目标细化能力标签 | 能力字符串 |
| `_escalate_auth(text, context_target, base)` | 授权升级；只扫描当前语句的不可逆/对外动词，pending 目标不继承删除、推送级别 | `read` / `local-write` / `irreversible` / `external` |
| `_cards_to_bids(cards, capability, confidence)` | 按能力声明生成代理出价 | `bids`, `candidates` |
| `_causal_anchor_snapshot(state)` | 只读汇总 `causal` 边、`AnchorRelation` 关系边与前提保留/排除审计；不参与裁定、不写记忆 | `context["causal_anchors"]` |
| `plan(...)` | 一轮语句 → `IntentPlan`；纯函数，`state` 仅用于只读锚点快照 | `IntentPlan` |
| `to_contract(plan_obj, ...)` | 规划结果落成可派发契约 | `TaskContract` |

**`IntentPlan` 关键字段**：`text`, `label`, `label_zh`, `confidence`, `probs`, `capability`, `auth_level`, `needs_clarification`, `fallback`, `rationale`, `candidates`, `bids`, `route`, `contract`, `context`。

**策略表**：`_POLICY` 将标签映射为默认能力、授权级别、是否允许委派。例如 `query` → `reasoning/read`，`execute` / `continue` / `expand` → `general-execute/local-write`，`reset` → `ops/irreversible`。

**授权边界（本轮修复）**

- `继续`、`好`、`补充` 可以继承 pending 任务对象和能力。
- 但 pending 标题里的“删除”“推送”不能自动把当前零指代短语升级成 `irreversible` 或 `external`。
- 副作用动词必须由当前语句显式表达；高风险级别进入 `clarify`，不自动派发。

**观察帧 / 结论帧分层（2026-12-17 实测接线）**

- 观察帧：`liquid_loop/intent/sidecar.py::observe_turn(text) -> dict`，输出 `label / abstain / top_score / margin`；由 `freehand_local.LocalSession.run` 的 `_observe_intent` 调用，记录到 `session.intent_sidecar` 与 journal `intent_sidecar`。只读：不改写 transcript、不追加消息、不触发工具、不参与派发决策；导入失败返回 `None`，主循环照常运行。
- 结论帧：`liquid_loop/intent/analysis.py::analyze(text, candidates=None, matcher=None) -> IntentFrame`，产出覆写判定结论；判定器异常降级 `insufficient`，不产出覆写帧。
- 两帧职责分离，不存在第二个判定后端；边界耦合复发时复核，不新增判定后端（对照备忘 G3，状态 mitigated）。

### L2 编排与执行层

**模块**：`liquid_loop_orchestrator/orchestrator.py`

| 微观对象 | 职责 |
|---|---|
| `OrchestratorTask` | 任务实例：`task_id`, `contract`, `status`, `difficulty`, `mode`, `assignee`, `attempt`, `decision`, `result`, `error` |
| `OrchestratorCore.enqueue(contract)` | 契约校验、难度评估、任务入队；契约无效时任务置 `failed` |
| `OrchestratorCore.enqueue_plan(plan)` | L1 规划结果入队；把标签、能力、授权、fallback、winner 记入 `decision.intent`；需要确认时置 `awaiting_confirm` |
| `OrchestratorCore.precheck(task_id)` | 安全刹车预检 |
| `OrchestratorCore.dispatch(task_id)` | 按出价/路由派发执行代理 |
| `OrchestratorCore.complete(task_id, result)` | 验收结果；验收不通过则任务不冒充完成 |
| `progress_guard.py` | `precheck_action(contract, action, state)` / `postcheck_result(contract, action, result, state)`；生产调用点 `orchestrator.py:224` / `:278` | 动作前复核契约 schema、inputs 接地、重复动作签名；结果复核越界与事实冲突。现状不复核目标对象身份在规划后变更（备忘 G1，待离线夹具复现漂移用例） |
| `refuse_rules.py` | `match_prohibited_condition(text)` / `refuse_condition_record(condition)` | 确定性禁止条件注册表纯函数判定；**当前无生产调用点**（骨架，阻塞于 refuse 契约冻结，备忘 B4 / G2）。模块禁止导入 safety / orchestrator / storage / memory_action / Bid / route |
| `liquid_loop/approval_ledger.py`（不在 `liquid_loop_orchestrator/` 下） | `ApprovalLedger`, `ApprovalRecord`, `StaleApproval` | 审批票据台账；`status` ∈ waiting / approved / rejected / reworked / bypassed，`decision` ∈ approve / reject / rework / direct_push；未接入编排派发链路；无「只读观察 vs 动作委派」模式枚举（备忘 G4，待 B6 卡片契约与显式授权） |

**契约模块**：`liquid_loop_orchestrator/contract.py`

| 微观对象 | 职责 |
|---|---|
| `TaskContract.goal` | 任务目标 |
| `TaskContract.inputs` | 允许使用的资料/数据清单 |
| `TaskContract.boundaries` | 能力、知识、工具边界 |
| `TaskContract.acceptance` | 完成判定规则 |
| `TaskContract.stop` | 停止条件与副作用触发点 |
| `TaskContract.metadata` | 能力、意图标签、上下文目标等簿记 |
| `validate_contract(contract)` | 五项契约完整性、副作用声明、边界标签合法性校验；fail-open 返回 `ContractReport` |

**执行代理边界**：执行代理只能看到契约内的 goal、inputs、boundaries、acceptance、stop 和 metadata；不能自行读取主会话完整历史，也不能绕过契约新增写入、删除或对外动作。

### L3 运行时记忆原语层

**模块目录**：`liquid_loop_orchestrator/`

| 模块 | 微观对象 | 职责 |
|---|---|---|
| `state_adjudicator.py` | `Adjudication`, `adjudicate(...)` | 旧记忆/冲突记忆状态裁定：KEEP / STALE / REPLACE / UNKNOWN |
| `premise_guard.py` | `filter_premises(...)`, `PremiseFilter` | 查询前提过滤；未决/失效记忆不作为当前作答前提 |
| `invalidation_fanout.py` | `expand_dependent_candidates(...)`, `FanoutResult` | 沿依赖边扩展受影响候选；候选扩展不产生自动删除 |
| `memory_action.py` | `MemoryActionDispatcher.dispatch(...)`, `ActionResult` | 调度 consolidate、attention、supersede、dissolve、delete、adjudicate、premise grounding、失效候选扩展等动作 |
| `acceptance.py` | `AcceptanceGate.check(...)` | 按契约验收规则判定结果是否满足要求 |
| `safety.py` | `SafetyBrake.check(...)`, `gate_decide(...)` | 低置信、不可逆、对外动作的确认与刹车 |
| `load_controller.py` | `LoadController.route(...)`, `recall(...)` | 负载模式、路由与候选冗余控制 |
| `failure_pair_audit.py` | `local_failure_pair_audit(...)` | 本地轨迹失败配对审计；成功轨迹与压缩失败轨迹按事件 ID 对齐，定位首个分叉事件和失败轨迹缺失的事实、状态、前置条件或结果上下文；只读、零 LLM；ACON 仅为外部来源标签 |
| `local_controlled_tool_dispatcher.py` | `LocalControlledToolDispatcher`, `build_local_controlled_tool_registry`, `LOCAL_CONTROLLED_TOOL_MAP` | 9 个受控工具由本地调度器按工作区边界派发；浏览器、审批回调、程序性注册表由外部注入；不承载原始 GenericAgent 完整前端、ADB、运行时装包或持久浏览器登录态 |

### L3.1 本地运行时模块说明

模块目录、公共 API、工具清单、调用示例、安全闸门和验证口径统一记录在 [local_runtime_modules.md](local_runtime_modules.md)。

- 本地失败配对审计入口：`local_failure_pair_audit(success_events, failure_events)`；CLI 为 `junshi-failure-audit`。
- 本地受控工具调度入口：`LocalControlledToolDispatcher.call(tool_name, args)`；该调度器没有独立 CLI。
- 压缩、结构化事件记忆、程序性 SOP 记忆和工具注册表作为相邻本地机制，在同一地图中分层列出。

## 2. 军师台账与闸门层

**根目录**：`/Volumes/Fishbook/液环/junshi/`

### 2.1 数据流

1. 调研报告 Markdown 落盘，§六写候选 JSON。
2. 候选登记进共享 `junshi_registry.json`（唯一真相源）。私有 `~/.workbuddy/distill/distill_registry.json` 随 WorkBuddy 于 2026-12-15 物理删除，双账本机制整体废止；`check_dual_registry.py` 文件名保留，功能已改为单账本自洽检查，不访问私有路径。
3. `feed_junshi.py` 跑 wire-gate / ab-gate；未授权只 dry-run。
4. 授权后写入 8790 `/remember`；`/list` 复查 `memory_id`。
5. `check_recall.py` 跑正向冷查询与负向查询，回写 `recall_status`、rank 列表、负向 rank、验收时间。
6. `closure_pipeline.py` 按 R0 → R1 → R1b → R2 → R2b → R3 收口；任一闸门失败，收口中断。

### 2.2 闸门脚本

| 脚本 | 职责 |
|---|---|
| `orchestrator/pre_landing_check.py` | 报告标识、证据锚、章节、评级、落地判断、反方视角、推荐标签检查 |
| `orchestrator/check_report_registry.py` | 报告候选 JSON 与 registry 的存在性、`memory_id`、applied 状态、`distill_type` 对账 |
| `orchestrator/check_registry.py` | 当前 `LC_` / `junshi_` 域严格校验：缺失 status、重复 ID；历史遗留只输出 HINT |
| `orchestrator/check_dual_registry.py` | 单账本自洽检查：status 不得缺失；applied 条目必须有 `memory_id`；不访问 `~/.workbuddy` 或任何私有路径 |
| `orchestrator/check_recall.py` | 冷查询召回验收；同一 registry_id / memory_id 在 `tools`、`items` 两段的匹配行都回写（单账本两段同步） |
| `orchestrator/debt_state.py` | 债务状态枚举、退役行与活跃 fed 候选公共判定；R1b、R2b 与单账本口径共用 |
| `orchestrator/sync_index.py` | 报告索引可定位性校验 |
| `orchestrator/aigc_guard.py` | AIGC 头块/正文污染扫描 |
| `orchestrator/closure_pipeline.py` | 收口管线；R2b 读取共享台账，要求已投喂候选有 `recall_status=pass`；台账自洽由 `check_dual_registry.py` 检查 |
| `feed_junshi.py` | 唯一投喂入口；wire-gate、ab-gate、幂等去重、`memory_id` 双侧回写 |

### 2.3 台账字段口径

**候选条目常见字段**：`id`, `name`, `source`, `distill_type`, `solves`, `principle`, `domain`, `triggers`, `local_path`, `status`, `memory_id`, `recommendation`, `cold_queries`, `negative_query`。

**本轮新增/固化的召回字段**：

- `recall_status`: `pass` / `fail`；缺失表示未验收。
- `recall_positive_ranks`: 正向冷查询 rank 列表，未命中为 `None`。
- `recall_negative_rank`: 负向查询中目标记忆出现的 rank；未出现为 `None`。
- `recall_checked_at`: 验收时间，ISO 秒级时间戳。
- 债务状态由 `debt_state.py` 统一判定：`open` / `mitigated` / `retired` / `waiting-data` / `closed`；退役行保留证据，但不进入活跃 fed 候选校验。
- `recommendation` 为投喂前路由标签；`--apply` 写入成功、状态切 `applied` 后该字段被清除，台账只保留已落地结论与 `memory_id` / 召回验收记录。

## 3. 一次任务的完整调用链

```text
用户语句
  ↓
L0 主会话构造 Context（pending + recent，有界快照）
  ↓
intent_plan.plan(text, cards, context, agent_id)
  ├─ require_agent_id: 校验规划调用方身份
  ├─ classify_turn: label / confidence / probs
  ├─ _refine_capability: 能力标签
  ├─ _escalate_auth: 当前语句授权级别
  ├─ _cards_to_bids: 代理出价
  └─ to_contract: TaskContract
  ↓
OrchestratorCore.enqueue_plan(plan)
  ├─ 契约校验
  ├─ decision.intent 簿记
  └─ awaiting_confirm 或 pending
  ↓
precheck 安全刹车
  ↓
dispatch 到执行代理（仅契约边界内）
  ↓
MemoryActionDispatcher 调度记忆原语（如需要）
  ↓
AcceptanceGate 验收结果
  ↓
L0 收到结构化结果；失败/阻塞时重新规划或向用户澄清
```

## 4. 子代理参与编排的合理位置

### 4.1 推荐：L1 分类 worker

**适合交给子代理的内容**

- 语义标签判断。
- 候选意图概率分布。
- 简短理由，例如“继续 pending 调研任务”“确认上一条授权”。

**不适合交给子代理的内容**

- 直接决定是否删除、推送、发布。
- 绕过 `TaskContract` 写记忆或台账。
- 读取完整会话历史后自行拼任务目标。
- 把 pending 标题里的风险词继承为当前授权。

**接口形态建议**

```text
输入：有界语句 + context snapshot（target / pending / recent）
输出：{label, confidence, probs, rationale}
收口：intent_plan 负责 capability、auth、bids、contract、clarification
```

### 4.2 执行代理只接契约

执行代理的输入应是 `TaskContract`，不是聊天记录。返回结构化结果与验收状态；若超出边界，返回 blocked 和原因，由编排层交回 L0。

### 4.3 澄清与重规划

- 低置信：`fallback=clarify`。
- `irreversible` / `external`：必须确认后才能派发。
- 契约无效：任务 `failed`，记录 `contract_invalid`。
- 验收不通过：不能标记完成。

## 5. 本轮修复落点

| 问题 | 修复位置 | 结果口径 |
|---|---|---|
| 投喂成功后 `register-only` 状态未切 applied | `feed_junshi.py._writeback_memory_id` | 空状态、candidate、register-only 均可在成功写入后切到 applied；rejected 等人工结论不覆盖 |
| recall fail 被存储成功掩盖；同 ID 在 tools/items 两段只回写一段 | `check_recall.py.writeback_recall` + `closure_pipeline.py` R2b | 召回结论回写 `tools` / `items` 两段匹配行；缺失或 fail 都阻断完整收口 |
| 报告 JSON 与 registry 双写漂移 | `check_report_registry.py` + closure R1b | 对账存在性、memory_id、applied 状态、distill_type |
| 历史债务与当期问题混在一起 | `check_registry.py` | `LC_` / `junshi_` 当前域 FAIL；其余历史条目 HINT |
| pending 风险词被 continue/confirm 继承 | `intent_plan._escalate_auth` | 授权升级只看当前语句；pending 只提供任务对象与能力 |
| 退役记忆仍被当作活跃 fed 候选对账 | `closure_pipeline.py` + `check_report_registry.py` + `debt_state.py` | retired / `closed-removed` 行跳过 R1b、R2b 活跃候选校验，台账证据保留 |
| 退役判定分散在多个闸门脚本 | `orchestrator/debt_state.py` | 公共 `is_retired` / `is_active_fed` / `debt_state`；R1b、R2b 只委托调用 |
| 空保形集合静默 reject | `liquid_loop.intent.conformal.decide` | 空集合返回 `ask`，先向用户澄清，不静默拒识 |
| 概率接近但 top1 仍可被直接派发 | `liquid_loop_orchestrator.intent_plan._ambiguity_metrics` | 计算 top1-top2 margin 与归一化熵；低 margin / 高熵进入 `clarify`，指标写入规划上下文 |
| 保形预测集合未接入规划层 | `intent_plan._conformal_decision` + `plan(qhat=...)` | `probs → predict_set → decide`；空集合 / 多候选 → `ask`（澄清），单候选 → `act`；`decide` 的 `reject` 在规划层降级为 `ask`，不静默硬拒识；未传 `qhat` 时状态 `uncalibrated`，退回 margin/熵兜底 |
| 多意图句缺候选拆分 | `intent_plan._split_clauses` | 规则切并列从句（逗号 / 分号 / 然后 / 另外 / 同时等），原文片段写入 `context["clauses"]`；不生成改写、不训练模型，不在本层压回单标签硬分类 |
| 目标关系未进入规划仲裁簿记 | `intent_plan.arbitrate_plan` + `OrchestratorCore.enqueue_plan` | `continuation` / `strengthen` 标记挂接既有目标，`conflict` 阻断挂接，`new_goal` 标记新开目标；仲裁只写 `context["arbitration"]` 与 `decision.intent.arbitration`，不改写标签、授权、出价或 fallback |
| 意图结果缺少离线审计记录骨架 | `intent_plan.build_intent_outcome` | 生成执行、澄清、纠正、拒绝、未知五类离线结果簿记；`external_sample=False`、`train_eligible=False`、`offline_only=True`；不接训练、校准或阈值调整 |
| 从句级标签与策略话术边界冻结 | `_split_clauses` + `policy_metadata` | 从句只保留文本片段，不补从句标签；允许/禁止动作与澄清话术仍为人工草稿占位，代码不替规则裁判补语义 |
| 标签边界与校准集泄漏未清点 | `scripts/build_label_ledger.py` → `docs/intent_audit/label_boundary_leakage.md` | 只读清点重复文本（118 / 唯一 111 / 重复 7）与原型 exemplar 原话泄漏（9 条）；记录四类待裁定标签边界；不生成新标签、不重训、不改校准集 |
| 标签边界裁定缺可执行规则 | `docs/intent_audit/label_boundary_rules.md` + `tests/test_intent_boundary_rules.py` | R1 correct/meta/discuss、R2 execute/expand、R3 continue/execute 优先序 + R4 多意图单标签优先序；16 条裁定与审计 §2.4 对账（改判 6 / 维持 10）；不改策略分发 |
| OOD 失效模式无目录与回归锚点 | `docs/intent_audit/ood_failure_modes.md` + `tests/test_intent_ood_failure_modes.py` | 10 条模式按原型/头/保形分类复核当前基线；锁定空集合/多候选 → ask、uncalibrated 兜底、OOD 阈值休眠现状；不新增派发护栏 |
| 校准集重复与原型原话泄漏待清洗 | `experiments/intent_engine/audit_20261212/clean_calibration.py` + `calibration_clean.jsonl` + `calibration_clean_ledger.json` | 清洗集 106 行；118 = 106 + 12（重复 7 + 泄漏 9 − 行级重叠 4）；幂等；原始 `live/` 文件哈希未变，产物不进入生产路径 |
| theory 候选登记前无可读 wire 预览 | junshi `feed_junshi.preview_wired()` / `preview_wired_by_id()` / CLI `--preview` | 只读快照含 core/extra tokens、落点路径、调用点与判定；复用 `judge_wired` 等既有口径；投喂硬门与 register-only 状态不变 |
| 分类器零重合静默归到首位 | `userintent.classify_detail(text, matcher)` | `top_score == 0`（与全部 exemplar 无词面重合）时 `abstain=True`；`classify()` 返回形状与行为不变，旧调用方零改动；abstain 标记目前只记录，不触发澄清兜底 |
| 意图侧车未接入主循环 | `intent/sidecar.py::observe_turn` → `freehand_local.LocalSession.run._observe_intent` | 只读旁路：记录 `session.intent_sidecar` 与 journal；不改写 transcript、不追加消息、不触发工具、不参与派发决策；导入失败返回 `None` |
| 影子覆写判定无 outcome 回填；undo 恢复后证据状态脱节 | `intent/shadow.py::reconcile` / `reconcile_state` + `storage.restore_undo` | 按 `anchor_id` 分组证据回填待判定记录（confirmed / rejected / pending，不提前判 rejected）；undo 覆盖快照后 fail-open 重跑 reconcile，计数计入返回字典 `intent_reconcile`；异常不阻断恢复 |
| 承接短语四处重复维护；normalize 未接入判定预处理 | `intent/phrases.py`（CONTINUE / SAME / CONFIRM / EXPAND / ANAPHOR / CONTINUE_OR_SAME）+ `matcher.skeleton` | 共享短语集合单点维护，旧本地别名保留测试引用；骨架抹除取值槽前先过 `normalize` 同义归一；gate 18 case 回归保持通过 |
| Freefall 上游四原则对照（调研 `junshi_doubao_20261217_01`） | junshi registry 4 条 theory 候选 → 8790；本地落点复核见备忘 §2.G | G3（观察 / 结论分层）本地已被 sidecar / analysis 覆盖（mitigated）；G1（动作前身份漂移复核）、G2（确定性快路径共享闸门）、G4（审批模式分级）保持原状，待本地故障证据、refuse 契约冻结或显式授权；本轮生产代码零改动、未新增生产枚举或 state 字段 |

> 意图引擎七轮整改的完整条目、测试编号与基线变化见 `docs/intent_engine_review_20261217.md` §7；本表只登记与编排链路直接相关的落点。

### 5.1 外部参考对照：LoopDrive 循环架构（arXiv:2612.06316v1）

LoopDrive 将 ViT 编码器与轨迹解码器改为共享循环块以压缩参数；消融显示评分器若也循环，参数量下降但安全判断指标回落。对照液环意图链路，只借规则层思路，不引入循环 Transformer：

| LoopDrive 做法 | 液环对应落点（实测符号） | 取舍口径 |
|---|---|---|
| 循环块权重复用，K 次迭代共享参数 | `SemanticMatcher._cache` 缓存原型/语句嵌入；分类单次前向 | 复用仅限嵌入缓存；意图分类器不加循环共享块 |
| 训练循环次数随机、推理可调 | 规划层按歧义度走 `act` / `clarify` / `ask` 分支（`intent_plan.plan`） | 决策分支是一次性路由，不设迭代次数旋钮，不重复跑分类 |
| 跨阶段状态条件化 | `intent_plan._context_snapshot` 携带 `pending` / `recent`；零指代短语先按上下文状态定类 | 上下文状态有界抽取，不做跨轮递归状态机 |
| 评分/判断模块保持独立（消融：评分器循环后判断下降） | `conformal.decide` 与语义匹配分离；`shadow.observe` 旁路记录，不混入生产判定 | 裁定与评分类模块维持独立，不并入循环主体 |
| 循环计算本身仍跑 K 次，参数收益 ≠ 计算收益 | 本机 M4 / 16GB、CPU 嵌入推理；重复前向无算力空间可换 | 否决：循环 Transformer、头路径循环、推理迭代计数机制 |

## 6. 已验证范围与未清债务

### 已验证

- 核心意图与记忆回归：48 passed（`test_intent_plan` 27、`test_invalidation_fanout` 3、`test_premise_guard` 2、`test_state_adjudicator` 3、`test_bounded_replan` 11）。
- 2026-12-12 收口新增规则与回归：`test_intent_boundary_rules.py` 45 passed、`test_intent_ood_failure_modes.py` 19 passed；全量 `pytest tests/` = **670 passed / 3 xfailed / 0 failed**（基线 606 + 45 + 19）。
- `orchestrator/test_registry_gates.py`：7 passed。
- `check_registry.py --quiet`：PASS，issues=0；`check_dual_registry.py --quiet`：PASS，issues=0。
- 两份当前报告 closure：R0/R1/R1b/R2/R2b/R3 全部 PASS；退役行只显示 retired，不再作为活跃 fed 候选阻断。
- `sync_index.py --verify`：G4 PASS。
- `aigc_guard.py scan`：1891 个 md clean。
- 版本一致性：junshi `1.2.6`，SKILL 头部 / §3 / CHANGELOG 一致；`versionctl.py --check` PASS。
- 保形预测测试：11 passed；空预测集合动作已从 reject 改为 ask；规划层 `_conformal_decision` 仍将 reject 降级为 ask。
- 收口产物：边界规则 `docs/intent_audit/label_boundary_rules.md`；失效模式目录 `docs/intent_audit/ood_failure_modes.md`；校准集清洗台账 `experiments/intent_engine/audit_20261212/calibration_clean_ledger.json`（清洗集 106 行；118 = 106 + 12，重复 7 + 泄漏 9 − 行级重叠 4 = 12）。
- 2026-12-16 本地调度器与审计回归：`test_failure_pair_audit.py` 7 passed；`test_local_controlled_tool_dispatcher.py` 14 passed；全量 `pytest tests/` = **766 passed / 22 skipped / 4 xfailed**。本地审计直接函数与 CLI smoke 通过；本地调度器文件链路、路径穿越拦截、禁用 code_run、注入浏览器/审批/SOP 调度 smoke 通过。
- 2026-12-17 意图引擎整改收口与 Freefall 投喂复核：全量 `pytest tests/` = **837 passed / 22 skipped / 4 xfailed / 0 failed**；`check_dual_registry.py` 与报告对账 `check_report_registry.py` 均 PASS，issues=0。Freefall 4 条 theory 候选已 applied 入 8790（memory_id：G1 `477b757fbf3e`、G2 `b9c05c383038`、G3 `916f8166e880`、G4 `bebadf25fe60`）；四条负向查询均未进入 top-5。
- 本地运行时模块地图：`docs/local_runtime_modules.md`；记录本地失败配对审计、液环本地受控工具调度器、上下文压缩、结构化事件记忆、程序性 SOP 记忆和工具注册表的调用边界。

### 未清债务（不得记为已完成）

- 5 条冷查询 fail 记忆已按授权从 8790 删除；共享/私有台账共 20 行标记 `retired` + `closed-removed`，保留 `memory_id`、rank 与冷查询证据备查。这不是召回通过，只是运行时失败资产退役留痕。
- 历史台账缺 `status` 与重复 ID 已做可逆元数据清账：缺状态回填为中性历史标签；重复 ID 保留两行信息，副本改 `__legacy-dup-*`；备份位于 `junshi/_scratch/ledger-backup/`。此操作不等于历史条目通过业务验收。
- Freefall 4 候选冷召回复核（top-k 5，agent=doubao）：G4 3/3 pass；G1 1/3、G2 2/3、G3 1/3 fail。未命中查询为上游 GUI 措辞，与本地规则书词汇不重叠；检索口径与既有 C1 债务同类，不改检索器、不回填生产阈值。本地落点：G3 已被 sidecar / analysis 覆盖；G1（身份漂移复核）、G2（快路径共享闸门）、G4（审批模式分级）无本地故障证据或授权，未改生产守卫、refuse 路径与审批枚举。
- theory 候选 wire 预览（**已落地**，junshi 1.2.6）：`feed_junshi.preview_wired()` / `preview_wired_by_id()` 与 CLI `--preview` 提供登记/投喂前只读快照（core/extra tokens、落点路径、模块外调用点、`judge_wired` 判定）；判定口径复用 `judge_wired`/`wire_tokens`/`runtime_call_sites`，未复制第二份判据；硬门仍在 `cmd_feed` 内 `verify_wired`，未过闸 theory 保持 register-only。残余后续：批量预览、与 closure 管线 R2 标签联动、`post_feed` 阶段批量审计。
- ACON / GenericAgent 来源边界（2026-12-16 实测口径）：本地只验证受控调度器与失败配对审计；原始 GenericAgent 的完整前端、ADB、运行时装包、动态工具自写入、持久浏览器登录态和真实浏览器/网络调用未验证。ACON 本地未做任务成功率或误删状态 A/B，论文中的压缩收益不得外推为液环本地轨迹成功率提升。当前环境缺 ruff，静态 lint 未跑通，文档不记为 lint 通过。
- 意图模型治理——本轮已收口：
  - 标签边界：三组重叠（`correct/meta/discuss`、`execute/expand`、`continue/execute`）裁定表 + 多意图单标签优先序落 `label_boundary_rules.md`；16 条分歧裁定索引与审计 §2.4 对账（改判 6：i=12/40/62/76/89/98；维持 10）。
  - OOD 失效模式：10 条模式目录落 `ood_failure_modes.md`，逐条复核当前基线；确认生产链路走原型相似度、不加载线性头；头路径塌缩 / reset 零样本登记为离线后续风险。
  - 校准集清洗：`clean_calibration.py` 幂等产出清洗集 106 行与来源台账；原始 `live/intent_labels.jsonl`、`live/head.npz` 哈希未变，清洗产物不进入生产分类路径。
- 意图模型治理——未清债务（不得记为已完成；2026-12-13 已落地离线 OOD 合成对照；分组：人工口径 / 缺样例 / 训练校准依赖 / 离线风险）：
  - 【阻塞·人工口径】定义性边界余例：i=21（理解/习惯交叉）、i=36（无清单证据的追加）、i=57（“接受…并行…”构造与 expand 原型矛盾）已在 `label_boundary_rules.md` 登记为低置信双候选边界例；剩余动作是人工先定标签口径，再谈代码固化，`_split_clauses` 目前只保留文本从句，不输出候选标签。测试层不替这三例伪造分类结果。
  - 【阻塞·缺真实样例】OOD 阈值：原型相似度分支已接线，阈值保持 `OOD_MIN_SIMILARITY=0.0`（分支记录分数、不触发）。2026-12-13 离线探针实测 ID 集 106 条：min 0.471 / p25 0.583 / median 0.645 / p75 0.679 / max 0.798；24 条合成无关领域探针 OOD：min 0.253 / median 0.421 / max 0.485，与 ID 下限存在轻微重叠。合成探针只做分布对照，不代表真实运行环境；阈值不得据此回填，仍需真实分离 OOD 样本复核。脚本 `experiments/intent_engine/audit_20261212/ood_similarity_probe.py`，探针 `ood_probes_synthetic.jsonl`，统计 `ood_similarity_stats.json`。
  - 【离线风险·生产未接线】头路径限制：2026-12-13 复核 `liquid_loop/`、`liquid_loop_orchestrator/` 生产模块无头引用；`live/intent_labels.jsonl` 119 行中 `reset` 样本 0 条；离线 `head.npz` 含 10 类，reset 偏置 -2.594。OOD 上向多数类 `execute` 塌缩；头结构上无法由零样本类输出 reset；头上线前置需 OOD 回放评测（含 reset 专项）、类别平衡与可交换性复核。
  - 【阻塞·训练/校准授权】后置步骤未动工：软标签生成、基于清洗样本的重训、在线漂移校准；覆盖口径由边际覆盖改逐类条件覆盖（含 APS 自适应评估）。2026-12-13 grep 复核：生产代码无软标签、无漂移校准模块；`conformal.py` 仅有全局 `coverage_note()`，无逐类条件覆盖。清洗集逐类样本：execute 39、source 29、query 10、correct 10、discuss 5、confirm 5、continue 4、expand 3、meta 1、reset 0；少数类不足以支撑逐类 held-out 校准。未改标签集合、训练头或线上样本。
  - 【阻塞·外部样例】外部来源补样：审计 §5.3 六类（事务槽位句、多人对话、跨语言句、连续修正链、寒暄闲聊、纯文字长论述）各攒到约 40 条前不谈训练；`diversity/turns.jsonl` 2204 行仍是本语料内部轮次，本语料内抽样已被审计判定为模板重复，不补。
- 环境债（2026-12-12 处置收口）：
  - 依赖清单：`numpy`（实验线性头 `intent/head.py` 与保形数学测试；生产原型分类路径不导入）；`torch` + `transformers`（`SemanticMatcher` 惰性加载，gate / shadow / three-state / live 相似度测试；bge-small-zh-v1.5 本地权重在位，嵌入维度 512）。
  - 处置口径：测试在可选依赖缺失时 `pytest.skip`（不再 collection ERROR 或 FAILED）；依赖登记为 pyproject 可选 extras `semantic`（torch + transformers）与 `experiments`（numpy），核心 `dependencies` 不变；生产模块（conformal、intent_plan、gate、shadow、memory_governance、rar）在缺依赖时仍可正常导入。
  - 本机已装版本：numpy 2.4.6、torch 2.15.0、transformers 5.27.0；本机 Apple M4 / 16GB / arm64（10 核），仅 CPU 嵌入推理，不做训练。
  - 实测口径：全量 `pytest tests/` = 670 passed / 3 xfailed / 0 skipped / 0 failed；3 条 xfail 为既有的模型能力边界标注用例（gate 标签集 C6 / C7 / C17）；规划器及相邻编排 48 passed；`selfcheck.py` ALL PASS。
  - 可复现安装：`uv pip install -e ".[experiments]"`（numpy）、`uv pip install -e ".[semantic]"`（torch + transformers）。skip 守卫保留，供无这些依赖的环境使用。
- 环境债（2026-12-15 处置收口）：语义/向量判据整体下线，零 LLM、零向量依赖回归铁律。
  - 判定改由 `intent/matcher.py` 的 `StructuralMatcher` 承担：剥离出处块与模板 → 取值槽抹成 `<V>` → 骨架 bigram Dice。无第三方依赖、无权重文件、无嵌入维度。
  - 删除 `SemanticMatcher`（bge-small-zh-v1.5，512 维）与上一轮临时接入的 `llm_matcher.py`（Qwen3.5-4B-MLX）；`semantic_available()` 恒返回 False 并携带下线原因。
  - 阈值坐标系随之更换：gate `SIM_FLOOR` 0.85（余弦尺度）→ 0.60（骨架 Dice 尺度），`SOFT_CEIL` 0.88 → 0.66。两个尺度不可互相换算；0.60 取自 18 case 扫描的峰值区间 0.54~0.63 中段。
  - 实测口径：全量 `pytest tests/` = 746 passed / 22 skipped / 3 xfailed，4.08 秒。skip 由 37 降到 22——原先「模型不在位即 skip」的用例现在实跑。
  - 三态保留、灰区取消：字面判据无连续分数可切，原 `LOW_BAND` 灰度带随语义判据一起下线。`insufficient` 仍由「正文剥空」与「候选全是出处壳」触发；「候选为空」明确判 `disjoint`（空库不应刷满判不准）。
  - 能力代价（已固化为测试断言）：整套换措辞的三类改写判不出——C6 骨架 0.149、C16 0.185、C7 0.429。方向安全：漏判只多留一条旧规则，不误删；要恢复只能把模型接回来，不做。
  - `pyproject.toml` 的 `semantic` extra 与 README 安装说明同步删除；`experiments` extra（numpy）保留。
  - 顺带收益：`live_collision` 全量对撞从「1378 对 × 0.7s ≈ 16 分钟附带跳过」恢复为 341 万对 1.8 秒跑完，判重 4465 对。
- 状态库治理（2026-12-15）：把程序生成的运行记录从证据库隔离，未删任何一行。
  - 真实库 2638 条里，被判定为「重复/覆写」的主体不是规则，是程序自己写的日志：
    上下文锚点日报、妙手上行事件、标签副本、`[compressed-knowledge]` JSON、`{"event": ...}` 拦截记录。
    它们共用模板、只差时间戳与编号，骨架天然高度相似。
  - 处置：两轮标记作废共 1243 条（`invalidated_at` 置位，原始行完整保留）。第一轮 987 条日志类，
    第二轮 256 条结构化事件记录。id 清单与备份：`liquidloop-state/cleanup_20261215_*.json`
    与 `memory/.liquid/state.json.bak.20261215_172053`。回滚只需清空对应 `invalidated_at`。
  - 效果：活跃 2613 → 1395 条；对撞判重 4465 → 272。18 case 不受影响（analyze 14/18、gate 14/18）。
  - 残余 272 对全部是 `[交叉候选]` / `[主动问题]` / `[变异候选]`，属液环自我演化的自产数据，
    未处置——清掉会破坏演化历史，交由人工判断。
  - 顺带修正 `structural_diff` 语义：原判「结构位集合不相等」，于是「旧侧无数字、新侧有 40」
    这类**新增内容**也被当成**取值替换**，导致模板相近的两条不同规则被判成版本关系。
    改为「两侧都出现且取值不同」才算替换。`_enum_values` 同步加英文词边界，
    避免 information 命中 info。实测该修正使告警面收窄，18 case 中 C2 由 supersede 退为 duplicate。


