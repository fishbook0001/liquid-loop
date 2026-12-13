# 历史冲突台账与遗留卡片只读盘点（2026-12-13）

## 结论

✅ 液环状态台账共 6 类来源，当前可直接进入意图夹具的文本样本为 0；台账只提供场景、处置结果和失败原因标签。
✅ 遗留 memory 卡片共 8 张，可作为债务 18 的旧真实卡片字段证据；这些卡片缺少结构化 `skills` 动作声明，顶层缺 `trust_level`，授权字段位置与 planner schema 不一致。
□ 台账元数据不能替代债务 15 话术、债务 16 禁止条件、债务 17 指标分子分母或负向样例。

## 扫描范围

| 来源 | 记录数 | 可用内容 | 不可用原因 |
|---|---:|---|---|
| `liquidloop-state/intent_shadow.jsonl` | 12 | 重叠 / 重复类评估元数据 | 无输入文本、预期标签或动作边界 |
| `liquidloop-state/orchestration_dispatch.jsonl` | 1 | 派发胜负与拒绝元数据 | 不含工具清单或动作授权映射 |
| `improvement_tracker/records.json` | 500 | 有效性 / 过度执行线索；207 `unjudgeable`、176 `unmeasured`、117 `effective` | 缺预期意图、实际意图和夹具 ID，不能直接计数 |
| `improvement_tracker/loop_decisions.json` | 500 | 人工复核 / 待授权边界线索；全部 `needs_human_review`，验证器未触发 | 不提供澄清话术，也不构成硬禁止条件 |
| `rule_selfcorrection/corrections.json` | 500 | 纠正意图场景线索；全部 `proposed`、未自动应用 | 需人工转写为离线夹具后才能回归 |
| `metrics/ledger.jsonl` | 3 | 结构指标告警 | 无意图标签、动作或样本字段 |

机器可读清单：`experiments/intent_engine/audit_20261213/history_ledger_inventory.json`。

## 遗留卡片字段差距

| 观察项 | 事实 | 债务映射 |
|---|---|---|
| 动作声明 | 8 张卡片均无 `skills`；`capabilities` 为自由文本能力列表 | 18：动作级 Bid / TaskContract 字段仍缺真实动作来源 |
| 信任级别 | 顶层 `trust_level` 全部缺失；miaoshou 在 `spec.trust_level` 存放字符串 `admin`；planner 缺失顶层信任时 Bid 默认 2，schema 只校验顶层整数 0/1/2 | 18：授权级别与信任级别兼容规则待人工冻结 |
| 端点字段 | `endpoints` 为 dict；planner `card_schema` 当前不读取、不校验 | 18：旧卡片端点契约尚未纳入边界校验 |
| 旧治理元数据 | `personality`、`status`、`updated`、`note`、`process_count`、`evidence_count`、`memory_count`、`nickname`、`re_enabled_at`、`cleaned_at` 为遗留展示 / 治理字段 | 18：需与动作、授权和能力字段分离 |

机器可读清单：`experiments/intent_engine/audit_20261213/legacy_memory_card_inventory.json`。

## 边界

1. 未读取 `chain_store.db` 记忆库正文；未读取 `trust.json` 及其历史备份的授权内容。
2. 旧卡片属于遗留 memory 卡片格式，不等于 intent planner Bid 卡片，也不等于 `AgentCardRegistry` 的 A2A 卡片。
3. 本次材料保持 `external_sample=false`、`train_eligible=false`；不进入训练、校准、类别平衡、阈值标定或线上指标。
4. 未改动 planner 路由、schema 决策、卡片授权映射或任何备份文件。
