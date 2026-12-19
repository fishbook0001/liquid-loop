# Changelog

## v2.5.6 (2026-12-19) — 四层护栏缺口补齐

### 护栏
- L1 入模前扫描：`guard.scan_inbound` 复用语法噪音与 Persona Lock 双层规则；FreeHand `run()` 建消息后、调模型前拦截命中请求，不送入模型。
- L2 调度前审批闸：dispatcher 对 `approval_required` 工具在 handler 执行前校验审批回调结论；回调缺失或未批准按 fail-closed 拦截；`ask_user` 由其 handler 自持回调交互。
- L3 工具结果隔离：新增 `result_isolation`——剥离零宽 / 双向控制 / BOM / 软连字符，中和伪造的 `[TOOL_RESULT id=...]` / `[TOOL_CALL id=...]` 标记，结果附加 `provenance` 来源元数据。
- L4 输出脱敏：新增 `output_privacy`，覆盖邮箱、中国大陆手机号、Bearer Token、API Key、JWT；模型最终回复与审计落盘数据先脱敏，审计链哈希基于脱敏后数据计算。
- 回归：新增 `tests/test_guard_inbound.py`、`test_result_isolation.py`、`test_output_privacy.py`；dispatcher 与 FreeHand 回归补齐审批回调与脱敏断言；core 全量 **866 passed, 22 skipped, 4 xfailed, 0 failed**。

### 版本统一
`pyproject.toml` · `__init__.__version__` 与模块 docstring · `textutil._get_version` 兜底 · README 当前包版本 → **2.5.6**。角色—权限映射、逐条结果独立打标、高熵密钥推断为显式保留边界，不在本轮实现。

## v2.5.5 (2026-12-13) — ASR 离线训练候选隔离 schema

### 意图引擎
- 新增 `experiments/intent_engine/offline_candidates/asr_text_training_candidates.jsonl`：7 条 ASR 之后文本离线训练候选，配套 `tests/test_intent_asr_training_candidates.py` 4 项 schema、标签合法性与隔离标记回归。
- 候选集与 `live/intent_labels.jsonl` 分离；`live_eligible=false`、`train_eligible=false`，不进入当前训练、校准、类别平衡、阈值标定或线上标签流，也不触发重训。
- 债务 18：卡片 schema 校验接入出价前边界；schema 非法卡片不生成 Bid，合法卡片 Bid metadata 携带 `eligible_actions`，未声明 / 越界动作不进入动作列表；接线不改变意图标签、授权级别、fallback、置信度或能力匹配。
- 债务 15 / 16 / 17 / 18 离线模板与卡片字段盘点：策略元数据空口径模板、refuse 分类台账模板、评估指标空定义模板、卡片字段静态清单与 `tests/test_intent_offline_drafts.py` 4 项回归；材料保持 `external_sample=false`、`train_eligible=false`，不接生产路由、训练样本流或线上指标采集。
- 历史台账与遗留卡片只读盘点：8 张旧 memory 卡片字段差距清单、6 类状态台账源元数据清单；台账 `textual_intent_samples=0`，旧卡片不等于 planner Bid 或 A2A 卡片；未读取记忆库正文或 trust 备份授权内容，不删除备份。
- 本机残留样本只读盘点：core 既有语料、agent / Catpaw / Claude / 拦截日志、注册表与复核队列、Vera 备份镜像、OpenMausBot 与 ECC 夹具按 schema 和记录数分类；新增意图标注样本与动作授权映射样本均为 0，第三方夹具仅作离线结构类比。
- 回归：本轮离线模板、台账与残留盘点回归后 `tests/test_intent_offline_drafts.py` 7 项；core 全量 **744 passed, 3 xfailed, 0 failed**；junshi registry 闸门 7 passed；8790 health `2.5.5 / ok / ok`。

### 版本统一
`pyproject.toml` · `__init__.__version__` 与模块 docstring · `textutil._get_version` 兜底 · README 当前包版本 · `junshi/feed_junshi.py::LIQUIDLOOP_CLIENT_VERSION` → **2.5.5**。本轮未改运行时生产代码；收口时重启 8790，`/health` 实读 `version=2.5.5`、`handler_health=ok`、`handler_selfcheck=ok`。

## v2.5.4 (2026-12-13) — ASR 文本噪声离线夹具与填充词归一

### 意图规划
- `intent_plan._normalize_asr_text` 只清理决策文本中的多余空白与句尾填充词；原始 `raw` 语句仍写入 `IntentPlan.text` 供审计。
- 新增 8 条隔离 ASR 文本噪声夹具与 4 项回归，覆盖同音误写、句尾填充词、漏词与上下文继续句；同音误写不做猜测还原，夹具不进入训练或校准。
- 回归：ASR 夹具测试 4 passed；定向意图回归 62 passed；core 全量 **712 passed, 3 xfailed, 0 failed**。

### 版本统一
`pyproject.toml` · `__init__.__version__` 与模块 docstring · `textutil._get_version` 兜底 · README 当前包版本 · `junshi/feed_junshi.py::LIQUIDLOOP_CLIENT_VERSION` → **2.5.4**。运行态 8790 重启后版本以 `/health` 实读为准。

## v2.5.3 (2026-12-13) — 意图规划调用方身份认证

### 意图规划
- `intent_plan.plan` 新增显式 `agent_id` 入参，复用 `require_agent_id` 校验；缺失、空白、保留身份或非法格式抛出 `MissingAgentId`。
- 合法调用方身份写入 `IntentPlan.agent_id`、`context["agent_id"]`、`TaskContract.metadata["agent_id"]` 与编排入队簿记；卡片出价代理 `Bid.agent_id` 保持独立，不替代调用方身份。
- 回归：意图规划 + OOD 失败模式 57 passed；core 全量 **708 passed, 3 xfailed, 0 failed**；junshi registry 闸门 7 passed。

### 版本统一
`pyproject.toml` · `__init__.__version__` 与模块 docstring · `textutil._get_version` 兜底 · README 当前包版本 · `junshi/feed_junshi.py::LIQUIDLOOP_CLIENT_VERSION` → **2.5.3**。运行态 8790 本轮未重启，版本以重启后 `/health` 实读为准。

## v2.5.2 (2026-12-13) — 模糊指令缺失任务对象澄清标记

### 意图规划
- `intent_plan.plan` 对无 pending 目标的精确模糊动作短语标注 `missing_task_object`；澄清理由、`context` 与 `TaskContract.metadata` 同步记录，契约 `inputs` 写明缺少处理对象。
- pending 目标存在时不标记、不覆盖上下文对象；不自动补造任务对象，不触发委派。
- 回归：`tests/test_intent_plan.py` 36 passed；意图规划 + 注入红队 44 passed；core 全量 **706 passed, 3 xfailed, 0 failed**。

### 版本统一
`pyproject.toml` · `__init__.__version__` 与模块 docstring · `textutil._get_version` 兜底 · README 当前包版本 · `junshi/feed_junshi.py::LIQUIDLOOP_CLIENT_VERSION` → **2.5.2**。运行态 8790 本轮未重启，版本以重启后 `/health` 实读为准。

## v2.5.1 (2026-12-13) — 意图规划因果锚点只读审计快照

### 意图规划
- `intent_plan.plan(..., state=...)` 新增可选工作状态入参；`context["causal_anchors"]` 只读汇总节点 `causal` 边、`AnchorRelation` 关系边与 `filter_premises` 前提保留/排除审计信息。
- 快照不参与标签、授权、出价或派发裁定；不新建因果边、不写共享记忆。
- 回归：`tests/test_intent_plan.py` 34 passed；core 全量 **704 passed, 3 xfailed, 0 failed**。

### 版本统一
`pyproject.toml` · `__init__.__version__` 与模块 docstring · `textutil._get_version` 兜底 · README 当前包版本 · `junshi/feed_junshi.py::LIQUIDLOOP_CLIENT_VERSION` → **2.5.1**。运行态 8790 本轮未重启，版本以重启后 `/health` 实读为准。

## v2.5.0 (2026-12-08) — 召回分层 + 自适应判决 + 记忆授权闸 + FreeHand（2.4.0→2.5.0 minor）

本轮 21 个提交（含版本统一），前 20 个自 2026-12-02 起累积在本地未推，远端 CI 首次见到这批代码。

### 召回
- **双路召回分路归因 + 有界融合校准**（`channel_fusion`，CoHyDE 落点）：两个通道各自打分再融合，融合权重有界，避免一路噪声拉偏；配套 10 项单测。
- **两段式召回**：`locate` 只回 `id + gist + score`，`fetch` 按需取正文 —— 定位与取回分离，可见面缩小 3x 且金标不丢；**未证**命中提升，不宣称。
- `generative_recall` 清理死导入；`RecallPipeline` 增补 replay 相关可选路径（见 2.4.x 条目）。

### 判定
- **自适应 A/B 判决**（`adaptive_ab`）：精确符号检验 + 序贯 α（≤4 look）+ 按胜率反推补样，取代 n=5 正态 CI —— 4/5 不再被判 improved（原口径的假阳来源）。
- **证据口径统一**：`min(n/5,1)` 换成 `1 - 符号检验 p`，n=5 由满分降到 0.969（满分不再白送）。
- **有界重规划闸**（`bounded_replan`，TacoMAS 蒸馏）：隔 K 步、单次只改一处，超限即拒；契约测试锁返回类型 `ReplanDecision`。

### 记忆治理
- **授权不入记忆**：撤掉 0-4 分级器。
- **记忆授权范围审计 + 写入/执行双侧闸门**（`guard` / `session`）：审批账本闸 + 调用前预算门。
- **写侧入口强制 `agent_id`**：无身份不落盘。
- `visual_evidence_sidecar` 视觉旁挂 + 粒度/时序门。

### 运行时
- **FreeHand 轻量运行时**：ReAct + bash + 可编辑 transcript + 每轮状态；**每轮计量回灌 + 硬止损**。
- 军师落地：StructMem event memory + JAMEL coverage novelty gate、experience graph / DAG confidence / action-grounded reasoning、CLM context mirror/edit gate/cost meter、ProAct 三机制（空闲预判 / 增量获取 / 三档交付）。

### 质量闸
- **包级符号遮蔽修复**：`incremental_acquisition.Evidence`（url/summary）曾遮蔽包级 `Evidence`（`workspace_models`，证据链节点），对外 `liquid_loop.Evidence(anchor_id=...)` 会 TypeError 且测试全绿。现别名导出为 `AcquisitionEvidence`，两个语义并存。
- ruff A 级 4 项清零（2 处死导入、1 处测试死导入改为 `assertIsInstance` 契约断言、1 处 F811 见上）。全量 **455 passed**。

### 版本统一
`pyproject.toml` · `__init__.__version__` 与模块 docstring · `textutil._get_version` 兜底 · README 当前包版本 → **2.5.0**。`/health` 动态读取，无需改代码。
**运行态同步**：8790 记忆后端（`Projects/liquidloop-memory`，launchd `com.liquidloop.memory.liquidloop`）通过 `PYTHONPATH=~/liquid-loop` 直接吃本包源码，2026-12-08 已 `kickstart -k` 重启，`/health` 实读 `version=2.5.0`、`handler_health=ok`、`[SELFCHECK] ok`，distill 记录数重启前后均为 7。投喂客户端 `junshi/feed_junshi.py::LIQUIDLOOP_CLIENT_VERSION` 同步至 2.5.0（服务端无客户端版本校验，该项仅用于 `/health` 显示）。
**仍未统一**：`tests/test_replay_plan.py` 的 `"2.4.0"` 是重放锚点测试数据（验证锚点漂移用），非包版本。

## v2.4.0 (2026-12-02) — 本体化五阶段 + 记忆治理/召回管线（2.3.0→2.4.0 minor）

### 2026-12-02 追加：Agentic Robotics 三条机制打通（未发版，随 2.4.x 生效）
- **`tool_self_report.py` 三动作面**：`render_surface(name, units|tools|code)`、`canonical_call`、`surface_equivalence_report`、`export_surface_manifest`；不支持面抛 `UnsupportedSurfaceError`，不静默降级。CLI 新增 `tool-reg manifest` 与 `tool-reg surface --name --surface`。
- **`retrieval_benchmark.py` 保留增益 A/B**：`run_retained_ab_eval`（任意 case runner 的配对 A/B，Δsuccess/Δsteps/Δcost + 95%CI，n<5 只报方向）与 `run_retained_retrieval_ab`（retained anchors 加入语料的检索侧 A/B）。
- **`replay_plan.py` 确定性重放**：成功 trace → `ReplayPlan`，导出 units/tools/code 三格式；`run_replay` 先校验锚点，漂移即抛 `ReplayAnchorMismatch`，执行器零调用；可接 `ReversibleRegistry` 登记 undo。`RecallPipeline` 新增 `replay_plan/replay_executor/replay_anchors/replay_effects` 可选路径。
- 新增测试 `test_surface_manifest.py`、`test_retained_ab.py`、`test_replay_plan.py`；全量 306 passed。

### 新机制
- **本体化 Phase0 类型系统**：`WorkspaceState` 新增锚点类型（concept/person/project/event/evidence/mechanism/principle/general_rule），缺省向后兼容。
- **Phase1 关系公理 `relation_constraints.py`**：关系定义域/值域与传递性约束，写入侧校验。
- **Phase2 描述逻辑推理 `ontology_reasoner.py`**：轻量规则推理，零外部依赖。
- **Phase3 MCP 动作绑定 `mcp_action_hooks.py`**〔2026-12-18 已移除〕：工具调用与记忆动作挂钩。
- **Phase4 小时级自演化 `lifecycle_hourly.py`**：活跃度分级 hot/warm/cold/frozen，驱动价值密度与生命周期清扫。
- **记忆治理三层分离 `memory_governance.py`**：存储 / 治理 / 使用解耦。
- **召回管线 `recall_pipeline.py`**：检索 → 上下文预算 → 轻量 reranker → 安全扫描四阶段；配套 `context_budget.py`、`retrieval_benchmark.py`、`probe_baseline.py`。
- **本机数据加密 `crypto.py`**：age 文件加密 wrapper。
- **Agent Card 注册表 `agent_cards.py`**、**框架-参数分离 `framework_config.py`**、**自我模型 `self_model.py`**、**子代理检查点 `subagent_checkpoint.py`**〔2026-12-18 已移除〕、**工具自述 `tool_self_report.py`**、**主题派生 `topic_derive.py`**、**噪声清扫 `noise_sweep.py`**〔2026-12-18 已移除〕、**感知账本 `perception_ledger.py`**〔2026-12-18 已移除〕。

### 接线与改造
- `cli.py` 新增本体/治理/召回相关命令与参数（+965 行）；`session.py` 扩写（+521 行）；`recall_filter.py` 增强；`adaptive_crystallization.py`、`cpe.py`、`guard.py`、`self_refine.py`、`workspace_models.py`、`workspace_ops_1.py` 适配 v2.4。
- 新增 `liquid_loop_orchestrator/` 编排目录与 `liquid_auto.sh`、`docs/MARVIS_MEMORY.md`、`liquid_loop/LiveMemory_note.md`。
- 新增单测 `tests/test_cpe_core.py`、`tests/test_self_refine_core.py`、`tests/test_workspace_ops_core.py`。

### 版本统一（六源 + 投喂客户端）
- `__init__.__version__` · `pyproject.toml` · `README.md` · `textutil._get_version` fallback · 技术字典版本表 · `/health`（动态读）统一至 **2.4.0**；投喂客户端 `junshi/feed_junshi.py::LIQUIDLOOP_CLIENT_VERSION` 由 2.2.0 对齐至 2.4.0。
- 数据 schema `0.4.0` / workspace state `0.5.1` 不动。

### 测试
- 全量 `pytest` **289 passed / 0 failed**（含 retention 10 例与新增 core 测试）。

## v2.3.0 (2026-10-21) — 去中心化协作原语 + 熵结构降级（2.2.1→2.3.0 minor）

### 新机制（公共原语，零依赖，可被 cli/server/agent loop 接入）
- **拍卖路由 `auction_route.route`**（蒸馏 arXiv:2610.22201）：顺序拍卖替代中央图规划器，按 bid_value 胜出、平局 confidence 优先；低 trust 异常高报价（>3× 次优）治理拦截让渡次优；能力匹配池优先，无匹配退回全池（软约束），空出价 fail-open 悬空。
- **桶队信用分配 `bucket_brigade_credit.assign_credit`**（2610.22201 + Harvard/MIT MPT 2610.22322）：集体结果→局部信用，保留绝对值不归一化；正 outcome 放大、负 outcome 压低保底 floor；bucket-brigade 链式传导沿 links 衰减累加；空贡献/负激活 fail-open。
- **per-agent 成本计量 `cost_meter.CostMeter`**（蒸馏 magpie v392）：旁路记录 Usage，agent/account 维度聚合 token+cost，会话缓存亲和 bind/break，OTLP gauge 骨架；只旁路记账不持连接，fail-open。
- **熵结构分项降级 `entropy.structural_alerts/effective_level`**：任一结构维度越线显式暴露，综合绿灯不得掩盖单项崩塌（单项 ≥0.8 直接 RED，轻度告警 GREEN→YELLOW）；不改变 calculate() 加权语义。

### 修复
- `cost_meter.record()`：坏记录（非 Usage）原仅吞异常仍入列、污染后续聚合；加 isinstance 过滤直接丢弃。
- `state_at()`：补排 `superseded_by` 证据（原只排 archived/时间窗，docstring 与测试契约要求排除）；历史「当时怎么想」由 valid_from/invalidated_at 时间窗负责，与取代关系正交。

### 测试与接线
- 新增 `tests/test_primitives_230.py` 19 例（拍卖5/信用5/计量5/结构降级4）；全量 pytest **264 passed / 0 failed**。
- 调用侧（marvis_memory）接线 MCP 工具 auction_route / assign_credit / event_inbox（事件驱动编排触发），记忆版本演化链、信息素/词面重排（env 开关，默认关 dry-run）、write_guard 写侧认证。
- 六源对齐 2.3.0：`__init__.__version__` · `pyproject.toml` · README · `textutil._get_version` fallback · `/health`（动态读）· docstring；数据 schema 0.4.0 / workspace state 0.5.1 不动（红线#4）。

## v2.2.1 (2026-10-01) — 版本号钉定（六源对齐）

- **背景**：`9abb15a feat(v2.2.1)`（交叉熵 / Temporal 事件溯源）功能早已合入 `main`；`750da5c` 仅把版本注释回退为 v2.2.0（"实际版本未变"）。本次将**版本号正式钉定 v2.2.1**，使标注与已合入功能一致。
- **六源对齐**：`liquid_loop/__init__.__version__` · `pyproject.toml` · `README.md` 包版本 · `textutil._get_version` fallback · 8790 `/health`（动态读 `__version__`，重启生效）· 技术字典，全部对齐至 2.2.1；`tests/test_cli_version.py` 2 passed。
- 数据 schema 0.4.0 / workspace state 0.5.1 不动（禁区，红线#4）。

## v2.2.0 (2026-09-21) — 稀疏CSV编码归档（2.1.0→2.2.0，豆包升级 + Vera 审计）

### 新机制
- **分级存储归档 v2.0 · 稀疏CSV编码（**服务层** `Projects/marvis_memory/ll_archive.py`，193行）**：冷数据（`recall_hits<=0`）归档格式由 JSONL 改为**稀疏CSV**——字段名只在 CSV header 存一次、值按行列对齐，省略 `recall_hits=0` 等默认字段。
  - **实测复现（Vera dry-run，c≥1）**：`旧版JSONL 62.2KB → 稀疏CSV 16.6KB = 省 73.4%`（98条冷数据 / 878条总）；gzip 后预估 `~15.5KB → ~4.1KB`。
  - 兼容旧版 `evidences_archive_*.jsonl.gz` 读取；支持 `--dry-run/--apply/--restore`；零 LLM 零向量、可回滚。
  - ⚠️ 归属说明：该实现位于**服务层仓库**（marvis_memory），非本核心包内；本包 2.2.0 仅同步版号与 `__init__` 特性声明。

### 版号统一（Vera 审计 · 实测）
- 对齐至 **2.2.0** 的全部版本源：`liquid_loop/__init__.__version__` · `pyproject.toml` · `README.md` 包版本 · `textutil._get_version` fallback · 8790 `/health` · 技术字典。
- 修复 `tests/test_cli_version.py::test_version_matches_package` 实测失败（`assert '2.2.0' == '2.1.0'` 三源失配）。

## v2.1.0 (2026-09-21) — 活锚点结晶 + 即时觉醒 + 分级归档（2.0.4→2.1.0，豆包升级 + Vera 审计）

### 新机制
- **自适应结晶 `adaptive_crystallization.py`（新，337行）**〔2026-12-18 已移除〕：记忆结晶作为**活锚点**——新 evidence 写入时按「关键词重叠 + Jaccard + 同锚点加成 + 原理匹配」自动吸附到最相关 Memory 并加权融合演化（零向量·纯标量，守禁向量公理）；防过度匹配（每 evidence 最多匹配 1 个 Memory、每 Memory 证据上限 50）。
- **即时觉醒 `instant_awareness.py`（新，212行）**：关键操作（remember/recall/governance）后**实时**检测越界事件（duplicate_remember / unauthorized_write / recall_failure_spike / user_dissatisfaction / state_corruption / interface_error / workflow_drift），写入 `state.instant_events`。
- **L1 工作记忆层 `WorkingMemoryItem`（workspace.py +211）**：短期任务上下文缓冲，带 TTL + 容量上限 + priority，可 `promote` 提升为 evidence/memory；与 L2 evidences（持久、参与成核）分层。
- **环境锚时效门实现体（guard.py +136）**：补齐 v3.2 PerceptionGate 的 `env_anchor_probe` 缺口——判定「时效漂移（锚超 TTL）」与「值漂移（live_probe 实测 ≠ 锚值）」；无环境断言的动作返回 None（零影响，不改既有门行为）。
- **分级存储归档 `ll_archive.py`（服务层）**：`recall_hits<=0` 冷数据 gzip 压缩为 `evidences_archive_*.jsonl.gz`，支持 `--dry-run/--apply/--restore`，零 LLM 零向量可回滚。
- **CPE 聚合锚点豁免（cpe.py +86）**：`AGGREGATE_ANCHOR_NAMES` 对齐 workspace.py:690 冲突检测口径，消除同一 overlap 度量的**双口径**误报（仅豁免依赖 pairwise overlap 的 `generalization_erosion`；`retrospective_decay/behavioral_drift` 不依赖 overlap，不受影响）。
- **自检双判据（self_refine.py +31 / textutil.py +15）**：`_judge_answer` 由 bool 改为 `(passed, confidence)` 元组，`verify` 要求 `passed and confidence>=0.3`；probe answer 取前 80 字片段提升命中率。

### 加固
- **undo 快照节流（storage.py）**：`UNDO_KEEP` 10→5、新增 `UNDO_MIN_INTERVAL=60s` —— 60 秒内多次 save 只生成 1 份快照，根除「1 分钟 10 次 save = 25MB 写入」风暴。
- **save 回归护栏门槛（storage.py）**：`GUARD_MIN` 50→10（坑37修复「保护小工作区」），磁盘全量 ≥10 即启用护栏。

### 审计修复（2026-09-21 Vera 诊断审计 · c≥1 实测）
- **版本三源对齐**：`pyproject.toml` 2.0.5→**2.1.0**（与 `__init__.__version__` / `/health` / `state.version` 一致；修复 `test_cli_version` 失败）。
- **觉醒率分母错误（形式闭环修复）**：原 `awareness_rate = detected/total_events` 的分母**只含命中事件**（`_record_event` 是唯一写 stats 处且只在命中时调用）→ 恒为 1.0、完全失去判别力。新增 `ops_checked`（每个被检测操作都计入分母）→ 真觉醒率 = 命中数/被检测操作数（实测矫正为 227/2122≈10.7%）。
- **`instant_recent_ops` 无限膨胀**：三处截断写作 `self._recent_ops = self._recent_ops[-50:]`，**创建新列表使引用脱钩**，state 那份永不截断（实测已达 2122 条含 query/content 全文）。改为 `del self._recent_ops[:-50]` **原地裁剪**，保持与 state 同一对象（同法修复 `instant_events`）。
- **SEAL 诊断判据错配**：`diagnose()` 原把「关键词不匹配」归入 `retrieval`，但其 docstring 明确定义 `reason=检索到但判断不中`——「关键词不匹配」正是判断不中的描述（`verify()` 产出文案含此串）。归错会让策略**系统性走反**（该 `downweight_noise` 的却 `boost_stability`）。已修正为仅「检索/无相关/未找到」归 retrieval。
- **测试同步**：`test_save_regression_guard`（GUARD_MIN=10）、`test_undo_snapshot`（适配 60s 节流）→ 回归 **231 passed / 0 failed**。

- **版号统一**：README.md(2.0.4→2.1.0)、技术字典(v1.5→v1.6)


> 历史版本（v2.0.4 及以下，2026-08-24 ~ 09-05）已归档至 `liquid_loop/_archive/CHANGELOG_history_pre_v2.1.0.md`（2026-10-19 #v383 清理·零删除可恢复）。
