# 意图引擎隔离合成夹具基线（2026-12-13）

## 1. 结论

- 现有 `live/intent_labels.jsonl`：119 行，其中 1 行为 `_meta`，118 条标注样本。
- 样本分布：execute 40、source 29、confirm 13、correct 11、query 10、discuss 5、continue 5、expand 3、meta 2、reset 0。
- 本次新增隔离夹具：`experiments/intent_engine/audit_20261213/synthetic_intent_fixtures.jsonl`，41 条，只用于离线边界探测与回归。
- 夹具标记 `external_sample=false`、`train_eligible=false`、`split=fixture`；不进入训练集、不用于 OOD 阈值标定、不触发重训或线上派发。

## 2. 现有样本与夹具盘点

| 位置 | 内容 | 口径 |
|---|---|---|
| `experiments/intent_engine/live/intent_labels.jsonl` | 118 条意图标注 + 1 行元数据 | 现有原型/训练相关样本；本轮未改写 |
| `experiments/intent_engine/pairs_synth.jsonl` | 200 条相似度对 | 同义/非同义配对，不是意图标签夹具 |
| `experiments/intent_engine/audit_20261212/diversity/turns.jsonl` | 2204 行内部语料 | 多样性审计材料，不能替代外部真实样本 |
| `experiments/intent_engine/audit_20261212/ood_probes_synthetic.jsonl` | 24 条 OOD 合成探针 | 领域无关探测，不覆盖十类意图标签 |
| `experiments/intent_engine/audit_20261213/synthetic_intent_fixtures.jsonl` | 41 条会话句式派生夹具 | 边界回归夹具；来源为离线归纳，不是真实外部采集 |

## 3. 标签缺口

| 标签 | 现有样本 | 夹具覆盖 | 缺口判断 | 可执行选项 |
|---|---:|---:|---|---|
| reset | 0 | 8 | 零样本；撤回/中止/暂停句无法从训练信号学到区分 | A. 离线记录原型与规则误判；B. 外部真实撤回样本取得授权后再补；C. 头路径上线前必须单独回放 reset 用例 |
| expand | 3 | 4 | 少数类；追加标记依赖既有清单或上下文 | A. 保留显式追加句作回归；B. 无清单证据的“也/补充”继续标边界低置信；C. 外部样本补齐后再评估原型 |
| meta | 2 | 5 | 少数类；工作方式规则与 correct/discuss 边界易混 | A. 夹具固化流程规则句式；B. 人工裁定边界例；C. 不把 meta 规则句误当一次性 execute |
| discuss | 5 | 4 | 少数类；判断征询与事实查询相邻 | A. 夹具区分可行性判断与事实询问；B. 低置信交澄清；C. 外部语料补立场/反问句式 |
| continue | 5 | 4 | 依赖 pending；裸动词不得脑补承接 | A. 夹具标记 `context_required=true`；B. 规划层只按 pending 短语绑定；C. 无上下文裸动作归 execute |
| correct | 11 | 4 | 样本量中等；异议/换思路句式仍可能漏判 | A. 离线记录误判；B. 补真实纠正句；C. 不改策略派发 |
| query | 10 | 4 | 样本量中等；事实询问与 discuss 相邻 | A. 夹具保留事实查询句；B. 边界例交澄清；C. 外部样本补进度/状态/可用性问法 |
| confirm | 13 | 4 | 长句确认可能漂向 continue/execute | A. 离线对比原型分数；B. 规则短语只承接 pending；C. 不据此调温度或阈值 |
| execute | 40 | 4 | 多数类；已有多数类塌缩风险登记 | A. 夹具只作执行动作回归；B. 不扩写训练集；C. 头路径上线前跑 OOD 回放 |
| source | 29 | 0 | 样本量充足；本轮不新增投料句，避免混入链接模板 | A. 维持现有边界；B. 外部素材入库前先审权限与标记；C. 不把普通“看看这个”判成 source |

## 4. 边界与禁止动作

- 不改 `live/intent_labels.jsonl`、原型 exemplar、`head.npz`、`intent_plan.py` 策略表或派发逻辑。
- 不把合成夹具标成外部真实样本；不用于类别平衡、阈值标定、重训或线上标签流。
- `context_required=true` 的 continue/reset 句子必须结合 pending 判断；单句夹具不能反推固定标签。
- 误判样本只进入回归夹具；是否进入校准或训练流程，需要样本来源、隔离口径和训练授权齐备后再决定。

## 5. 本次回归证据

- 基线：`test_intent_plan.py`、`test_intent_boundary_rules.py`、`test_intent_context.py` 89 passed。
- 新增夹具测试后：`test_intent_synthetic_fixtures.py` 等 94 passed。
- 夹具字段、标签合法性、ID/文本唯一、隔离标记、外部链接缺失和少数类覆盖由测试锁定。
- 离线回放：`docs/intent_audit/synthetic_fixture_replay_20261213.md` 与 `experiments/intent_engine/audit_20261213/fixture_replay.jsonl`；41 条记录 top1、置信度、margin、熵和预期标签对比。
- 未命中复核：`docs/intent_audit/synthetic_fixture_replay_review_20261213.md` 与 `fixture_replay_review.jsonl`；23 条按原型稀疏、上下文缺失、邻界相邻、夹具歧义归因。

## 6. 下一步可执行选项

1. **离线分类回放（推荐先做）**：在 matcher 可用时对 41 条夹具记录 top1、置信度、margin、熵和规则兜底结果；错误样本保留场景说明，不改生产代码。
2. **真实外部样本补样**：先确定来源、采集口径、隐私清理和训练/校准隔离；未取得授权前不接入 `live/`。
3. **边界人工裁定**：复核 continue/confirm/expand 与 pending 相关的邻界句；单句不可解的保持澄清，不硬标签。
