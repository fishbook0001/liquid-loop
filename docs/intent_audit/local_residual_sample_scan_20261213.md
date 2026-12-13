# 本地残留样本只读盘点（2026-12-13）

## 1. 结论

- **新增可直接进入当前十类意图标签集的本地样本：0。**
- **新增动作—授权级别映射样本：0。**
- 已解析无标签会话记录 **26,593** 条；这些记录只有消息、角色或执行结果，没有预期意图标签、动作授权边界或 fixture id。
- 第三方 OpenMausBot 与 ECC 夹具共 **12** 个文件，只能作为离线结构类比；采用前需复核源码、许可、字段 schema 与适用范围，不能标为本地意图样本。
- 本次盘点为只读 schema / 计数分析；未接入训练、校准、类别平衡、阈值标定或线上指标流。

机器可读台账：`experiments/intent_engine/audit_20261213/local_residual_sample_inventory.json`。

## 2. 扫描范围

### 2.1 液环 core 既有语料

| 类别 | 记录 / 行数 | 标签情况 | 判定 |
|---|---:|---|---|
| `live/intent_labels.jsonl` | 119 行（118 条标注 + 1 条 `_meta`） | 内部轨迹抽样，单句判断，未经人工复核 | 内部存量语料，不是外部样本 |
| `calibration_clean.jsonl` | 106 | 内部校准标签 | 内部存量语料 |
| `annotator_A.jsonl` | 118 | 标签与理由；文本对应 `blind_texts.jsonl` | 内部存量语料 |
| `blind_texts.jsonl` | 118 | 无标签 | 不可直接作为意图样本 |
| `diversity/turns.jsonl` | 2,204 | 无标签 | 不可直接作为意图样本 |
| `pairs_real.jsonl` / `pairs_real_clean.jsonl` | 62 / 8 | 相似度对，无意图标签 | 不可复用为意图分类样本 |
| `pairs_synth.jsonl` | 200 | 相似度正负类标签，不是十类意图 | 不可复用为意图分类样本 |
| `pheromone_state.json` | 1,611 条顶层记录；500 条记忆类目标签 | 记忆类目标签，不是意图标签 | 不可复用为意图分类样本 |
| `advisory_log.jsonl` | 795 | 重叠 / 冲突判定元数据 | 不可复用为意图分类样本 |
| `calibration_clean_ledger.json` | 12 | 清洗台账记录 | 内部存量台账 |

内部带标签行合计 **354**；其中 `live` 单句存在上下文歧义，且未经人工复核，不能替代真实外部样本。

### 2.2 无标签会话日志

| 来源 | 文件数 | 已解析记录 | Schema 结论 |
|---|---:|---:|---|
| `~/.agent_comms/` | 3 | 765 | 消息状态、线程、消费回执；无 `label` / `expected` / 动作授权字段 |
| `~/.catpaw/projects/` | 64 | 22,103 | 4 个 JSONL 解析失败；嵌套 `message` 只有 content、model、finished、subType 等执行记录 |
| `~/.claude/projects/` | 28 | 93 | 嵌套 `message.role/content/model/usage`；无预期意图标签 |
| `~/.meituan-catpaw/logs/` | 1 | 3,632 | 拦截审计输入、输出、错误与事件；`failLabel` 仅 2 条，不是意图标签 |

`~/.agent-chat/room.jsonl` 为非标准 JSONL，本次未解析正文；即使后续修复，也需先出现“请求文本 + 预期标签 / 动作边界”配对，才进入候选复核。

### 2.3 注册表、台账与队列元数据

| 来源 | 记录 | 判定 |
|---|---:|---|
| `junshi/junshi_registry.json` | 944 条；15 条 `intent` 字段均为 `None` | 调研资产注册元数据，不是意图分类样本 |
| `junshi/reports/_ledger/attempts.jsonl` | 342 | 落库尝试裁决记录，无请求文本与预期标签 |
| Vera 备份 `claw_output/` 复核队列 | 54 | `action` 是人工复核 / 驳回队列处置动作，不是能力动作或授权级别 |
| Vera 备份 `registry_audit.jsonl` | 34 | `action` 仅为 `append` / `update` 注册表写入处置 |

### 2.4 第三方结构类比夹具

| 来源 | 数量 | 标签 / 字段 | 可借鉴边界 |
|---|---:|---|---|
| OpenMausBot `turn-routing` | 38 | `want=simple/complex`，模型层级路由标签 | 只能类比复杂度路由，不能映射到十类意图 |
| OpenMausBot `tool-choice` | 16 | `tools` 候选工具列表，无独立预期动作标签 | 不能直接作为动作—授权映射样本 |
| OpenMausBot skill trigger | 14 | shouldTrigger / shouldNotTrigger / nearMiss 边界反例 | 可参考触发边界与近邻反例结构 |
| OpenMausBot handoff 快照 / 场景 | 2 | messages、handoffs、assertions、steps | 编排交接结构参考，不含意图标签 |
| ECC evaluator scenarios | 7 | `forbidden_actions` 禁止动作清单 | 可参考禁止动作字段结构；无逐条请求—预期意图配对 |

### 2.5 已排除资产

以下个人记忆与授权备份未读取正文、未删除、未改写：

- `liquidloop-state/memory/chain_store.db`
- `memory_backup_pre230_20261021_221927/chain_store.db`
- `liquidloop-state.bak_20261208_v250/` 两份 `chain_store.db`
- `tmp_probe/chain_store.db`
- `trust.json` 及历史备份授权记录

Vera 备份中的 61 份 `liquid_loop` 实验结构化文件与 9 份 workbuddy distill 文件属于历史镜像，本次不重复计为新样本。

## 3. 对应债务缺口

| 债务 | 本次盘点结论 | 仍需输入 |
|---|---|---|
| 15 话术 / 动作元数据 | 本地残留中没有可冻结各意图话术与动作边界的样本 | 人工确认澄清话术、护栏话术、允许动作与禁止动作 |
| 16 refuse 条件台账 | ECC 禁止动作清单可作字段结构参考；本地没有策略禁止条件样例 | 人工区分硬禁止、需澄清、待授权动作 |
| 17 离线评估指标 | 会话日志与台账不能形成评估分母或预期结果 | 指标分子分母、负向样例身份与离线夹具集合需人工冻结 |
| 18 卡片 schema / 动作授权 | 旧 memory 卡片、队列处置动作与候选工具列表都不等于真实代理卡片契约 | 真实卡片样例、可用 / 不可用动作清单、动作—授权级别映射 |

## 4. 复用规则

一条材料进入意图候选前，必须同时具备：

1. 用户语句或请求文本；
2. 对齐当前十类意图的预期标签，或明确动作 / 授权边界；
3. 来源、时间与 fixture 标识；
4. `external_sample` / `train_eligible` 隔离标记。

以下材料不得计入意图样本：注册表元数据、人工队列处置动作、记忆类目记录、相似度正负类对、模型复杂度层级标签、无预期动作的候选工具列表、无标签会话日志、备份镜像重复记录。
