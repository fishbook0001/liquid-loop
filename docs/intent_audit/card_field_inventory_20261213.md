# 卡片字段静态盘点（债务 18，2026-12-13）

## 结论

本次只盘点 core 现有源码、测试字典与离线夹具中真实出现过的卡片字段；未观察到运行期 planner Bid 卡片样例。遗留 memory 卡片在 `legacy_memory_card_inventory.json` 单独盘点，清单不反推视频概念，也不把未观察到的字段写入生产 schema。

机器可读证据：`experiments/intent_engine/audit_20261213/card_field_inventory.json`；历史台账与旧卡片报告：`docs/intent_audit/history_conflict_and_legacy_cards_20261213.md`。

## 字段状态

| 字段 | 状态 | 证据位置 | 残余缺口 |
|---|---|---|---|
| `agent_id` | schema 已校验 | `tests/test_intent_plan.py`、`selfcheck.py`、卡片夹具 | 动作—授权级别映射未盘点 |
| `name` | schema 支持，测试字典未观察到 | `card_schema.py`、`intent_plan.py` | 缺真实样例前不新增必填规则 |
| `capabilities` | schema 已校验 | `tests/test_intent_plan.py`、`selfcheck.py`、卡片夹具 | 能力文本与结构化工具/动作清单尚未分离 |
| `skills` | schema 已校验 | 卡片夹具 | Bid / TaskContract 尚无独立动作级选择字段 |
| `trust_level` | schema 已校验 | `tests/test_intent_plan.py`、`selfcheck.py`、卡片夹具 | 信任级别与意图授权级别兼容规则未冻结 |
| `card_version` | schema 已校验 | 卡片夹具 | 缺真实版本演进样例，不推断兼容规则 |
| `metadata` | schema 支持，测试字典未观察到 | `card_schema.py` | 字段用途与边界待真实卡片确认 |
| `role` | 仅能力 blob 使用，schema 未校验 | `intent_plan._card_blob` | 取得真实样例前不进入结构化 schema |

## 动作字段

| 字段 | 状态 | 说明 |
|---|---|---|
| `skills[].id` | schema 已校验 | 动作标识首选 `id`，缺失时回退 `name` |
| `skills[].name` | schema 已校验 | 动作标识回退字段，同时进入能力匹配文本 |
| `skills[].min_trust` | schema 已校验 | 动作要求信任级别高于卡片 `trust_level` 时，不进入 `eligible_actions` |

## 未闭环边界

1. 真实代理卡片契约、可用工具清单、不可用动作清单与动作—授权级别映射仍待人工/真实样例输入。
2. 当前 `eligible_actions` 只进入 Bid metadata；动作级 Bid / TaskContract 字段未新增。
3. 本盘点不引入外部 MCP 服务、运行时依赖或网络调用，也不改变意图标签、授权级别、fallback、置信度或能力匹配。
