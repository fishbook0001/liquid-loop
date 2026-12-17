# 意图演化最小闭环设计：短语晋级/降级与结果回流（2026-12-18）

## 0. 元信息

- 仓库：`/Volumes/Fishbook/液环/liquidloop-core/`；设计范围 `liquid_loop/intent/` 与只读侧车 `sidecar.py`。
- 性质：**设计文档**，本轮未改动运行时代码、未接入生产打分路径。
- 测试基线（本文写就时实跑）：**837 passed, 22 skipped, 4 xfailed**，0 失败。
- 铁律约束：运行时路径零 LLM、零向量、零外部权重；所有调整可审计、可回滚、fail-open。
- 关联文档：`docs/intent_engine_review_20261217.md`（接线现状、P0/P1/P2 路线与已落地六轮整改）。

## 1. 目标与非目标

### 1.1 目标

把意图分类从「静态短语表 + 固定阈值」推进到**结果回流驱动的短语成员资格自适应**：

1. 记录每轮分类判定及其真实结局（被采纳 / 被纠正 / 待观察）；
2. 已确认的稳定短语沉淀进 exemplar 表，被纠正或长期低分差的短语降级或退出；
3. 自适应只作用于短语成员资格，类别边界、判据算法、打分公式保持不变；
4. 全部调整留快照、可回滚，先旁路复核再接入打分。

### 1.2 非目标（本轮明确不做）

- 不自动新增意图类别；`UserIntent` 十类枚举保持固定。
- 不做短语文本融合、加权合并；每条 exemplar 保持独立字符串。
- 不做在线权重训练、不调 softmax 温度 `TEMP`、不学分类参数。
- 不引入向量、嵌入或本地模型进入规则判定路径；语义缺口仍由可选旁路承担。
- 不改动记忆覆写判定链路（`shadow.py` 的 supersede confirmed/rejected 口径与本设计分开）。
- 不自动把观察到的新写法写入 exemplar；新短语必须经人工确认。

## 2. 现状取证（代码锚点）

| 能力 | 代码位置 | 现状 |
|---|---|---|
| 分类打分 | `userintent.prototype_similarity` | 各类 exemplar 与输入的最大字面相似度；`max(similarity(text, e) for e in EXEMPLARS[class])` |
| 分类详情 | `userintent.classify_detail` | 返回 `label / probs / top_score / margin / abstain`；未返回命中的具体 exemplar 短语 |
| 静态短语表 | `userintent.EXEMPLARS` | `dict[UserIntent, tuple[str, ...]]`，代码常量，无运行时增减通道 |
| 只读侧车 | `sidecar.observe_turn` | 主循环旁记录 label/abstain/score/margin/probs；不改写 transcript、不参与派发 |
| 校准样本流 | `calibration.record / load_samples` | pending 行只追加；`pending=False` 且 label 非空才进入 conformal 校准样本 |
| 写规则结局回填 | `shadow.observe / backfill / reconcile / reconcile_state` | 仅覆盖 supersede 记忆覆写判定；按证据 `superseded_by` / `invalidated_at` 回填 confirmed/rejected |
| 字面相似度 | `matcher.similarity` | bigram Dice，骨架抹取值槽；零依赖 |
| 绑定分差 | `cognition.bind / margin` | 记忆候选绑定的 top1–top2 分差，防歧义覆写 |
| 编排衔接 | `liquid_loop_orchestrator/intent_plan.py` | pending 任务与承接短语先于分类器处理；分类器本体保持无状态 |

### 2.1 已闭环与缺口

**已在位**

- 侧车每轮落分类结果；校准 pending 行可经真实标签确认后成为 conformal 样本。
- 记忆覆写判定有自动结局回填；异常全吞，不阻塞写入。

**缺口（本设计要补的部分）**

1. **分类结局未回流**：侧车只记「判了什么」，没有「判对还是被纠正」；`CORRECT` 轮次未被识别为上一轮标签的纠正信号。
2. **exemplar 无生命周期**：短语一经写入静态元组，既不会因反复确认而沉淀，也不会因被纠正而退出。
3. **归因不到短语**：分类结果只落到类别，未记录是哪条 exemplar 赢得最大相似度；无法做短语级计数。
4. **参数无可回滚载体**：exemplar 与阈值散落在代码常量中，改动无快照、无基线对照。

## 3. 概念界定：这是 exemplar 强化/衰减，不是记忆结晶

记忆结晶（`adaptive_crystallization.py`，待剥离评估）作用于证据条目：合并多条事实文本、按证据数加权更新内容、两条一致证据触发初步结晶。意图侧的对象是**短语 → 类别的绑定关系**，二者机制不可照搬。

| 维度 | 记忆结晶（不复制） | 意图短语自适应（本设计） |
|---|---|---|
| 作用对象 | 事实证据文本 | exemplar 短语字符串 + 类别归属 |
| 处理动作 | 文本加权融合成一条内容 | 成员资格晋级 / 降级 / 退出；文本永不合并 |
| 成核门槛 | 2 条一致证据即可初步结晶 | 需多次确认 + 分差达标；单样本不晋级 |
| 吸附行为 | 结晶锚点主动吸引相似证据 | 短语只由结局判定归属，不按相似度跨类吸附 |
| 计数含义 | 频次反映证据累积 | 频次 ≠ 正确；未被确认的命中不加分 |

> 命名上称「短语注册表（exemplar registry）」，不沿用「结晶」一词，避免把已从记忆侧否定的融合壳换名重建。

## 4. 闭环架构（四段）

```
用户轮次
  └─ sidecar.observe_turn ──► 分类记录（label / margin / matched_phrase / probs）
                                    │
                          pending 结局记录（复用校准流口径）
                                    │
            ┌─────────────────────┼─────────────────────┐
            │                     │                     │
      下一轮 CORRECT          人工标签确认            无纠正信号
            │                     │                     │
          corrected            confirmed              保持 pending
            └─────────────────────┼─────────────────────┘
                                    ▼
                      exemplar_registry 计数与状态机
                                    │
                 晋级 / 降级 / 退出（旁路复核）
                                    ▼
            稳定短语只读参与分类打分；临时短语不参与
```

### 4.1 S1 结局记录（复用现有侧车与校准流）

- 侧车记录在现有字段基础上补 `matched_phrase`：取得最大相似度的那条 exemplar 原文；打分为 0（abstain）时为空。
- 结局取值与 `shadow.py` 口径对齐，三态 + 待观察：
  - `confirmed`：标签经人工确认，或后续轮次明确支持；
  - `corrected`：下一轮被 `CORRECT` 意图纠正，或人工覆盖标签；
  - `pending`：观察期内无可判信号。**未被纠正不等于 confirmed**，不做反向推定。
- `corrected` 的解析前提：纠正轮次的指代/对象能指回上一轮；解析不出 referent 时记 `pending`，不猜。
- 分类结局流与 `shadow` 写规则结局流**分文件、分口径**，统计不混算。

### 4.2 S2 短语注册表（独立 JSON，基线快照可回滚）

注册表是代码静态 `EXEMPLARS` 的**覆盖层与追加层**，不是替代表：运行时先加载静态基线，注册表只声明状态调整；注册表缺失或损坏时回落到纯静态表，行为与现状一致。

存储位置（与现有状态日志同级）：

```
/Volumes/Fishbook/液环/liquidloop-state/intent_exemplar_registry.json
```

### 4.3 S3 规则内状态机（纯计数 + 分差，无训练）

- **晋级 provisional → stable**：同一短语绑定同一类别，累计达到确认次数下限，且近期结局分差不低于门槛；稳定短语才进入 `prototype_similarity` 候选。
- **降级 stable → provisional**：出现一次 corrected；或连续多次低 margin；或短语被人工标注存疑。
- **退出 retired**：降级后再次被纠正，或长期无确认命中；退出短语不再参与打分，记录保留以便复盘。
- 阈值为待标定默认值，落地时对现有 18 条 gate case 与侧车历史日志复核后定值；本文不声称最优。

### 4.4 S4 旁路复核与开闸

- 注册表先以旁路模式运行：计数、晋级建议只写日志与快照，不改打分输入；
- 对照基线：同批历史轮次分别用静态表与注册表打分，比对 label 分布与 abstain 变化；
- 复核通过后，稳定条目才只读接入打分；临时与退出短语不参与相似度最大值竞争；
- 每次注册表写入带版本号与基线快照 hash，支持整表回滚到上一版本。

## 5. 数据结构

### 5.1 短语条目 `PhraseEntry`

| 字段 | 类型 | 说明 |
|---|---|---|
| `class` | `UserIntent` / str value | 所属类别，固定十类之一 |
| `phrase` | str | 独立 exemplar 原文，不做归一合并 |
| `status` | `provisional / stable / retired` | 生命周期状态 |
| `confirmed` | int | 结局为 confirmed 的次数 |
| `corrected` | int | 结局为 corrected 的次数 |
| `last_outcome` | `confirmed / corrected / pending / ""` | 最近一次结局 |
| `last_margin` | float | 最近一次分类 top1–top2 原始分差 |
| `last_ts` | str | 最近结局时间戳 |
| `source` | `manual / observed` | 人工确认入表，或观察沉淀 |
| `note` | str | 人工备注 / 降级原因 |

### 5.2 分类结局记录（追加到侧车/校准流行）

| 字段 | 类型 | 说明 |
|---|---|---|
| `log_id` | str | 与 `shadow` 同款可回填标识 |
| `ts` | str | 记录时间 |
| `label` | str | 侧车分类标签；abstain 为空 |
| `matched_phrase` | str | 命中的 exemplar 原文；未命中为空 |
| `probs` | dict[str, float] | 类别概率分布 |
| `top_score` | float | 原始最大相似度 |
| `margin` | float | top1–top2 分差 |
| `outcome` | `pending / confirmed / corrected / unknown` | 结局，默认 pending |
| `outcome_note` | str | 纠正来源 / 人工标注说明 |

### 5.3 注册表快照 `RegistrySnapshot`

| 字段 | 说明 |
|---|---|
| `version` | 单调递增版本号 |
| `baseline_exemplar_hash` | 静态 `EXEMPLARS` 基线指纹，基线变更时告警 |
| `entries` | `list[PhraseEntry]` |
| `updated_at` | 写入时间 |
| `changed_by` | 变更来源：`rule`（状态机）/ `manual` |

## 6. 拟新增模块与接口（阶段 2 落地，当前不接入生产）

建议文件：`liquid_loop/intent/exemplar_registry.py`；测试：`tests/test_intent_exemplar_registry.py`。

```text
load(path: Path | None) -> RegistrySnapshot
save(snapshot, path: Path | None) -> bool                     # fail-open，追加版本
record_outcome(log_id, outcome, note="") -> bool              # 回填分类结局
attribute_turn(detail: dict) -> PhraseEntry | None            # 按 matched_phrase 定位条目
evaluate(entry: PhraseEntry) -> PromotionDecision             # 返回 promote / demote / retire / keep
apply_decision(entry, decision) -> PhraseEntry                # 状态迁移，计数落表
stable_phrases(class) -> tuple[str, ...]                      # 仅 stable 条目供打分使用
snapshot() -> RegistrySnapshot
restore(version: str) -> bool                                 # 回滚到指定版本
```

接入边界：

- `prototype_similarity` 的候选集由「静态 EXEMPLARS ∪ 注册表 stable 条目」组成；provisional / retired 不进入最大值竞争。
- 注册表读取失败、JSON 损坏、字段缺失：回落静态基线，记异常日志，不抛给主循环。
- 不新增 CLI 写命令；人工确认入口先以注册表 JSON 编辑 + 版本快照形式提供。

## 7. 落地分期

| 阶段 | 内容 | 接线范围 | 验收要点 |
|---|---|---|---|
| P0 基线冻结 | 导出当前 `EXEMPLARS` 快照指纹；锁定现有 35 个 intent 测试与 18 条 gate case | 无运行时改动 | 基线测试全过；指纹可复算 |
| P1 结局记录 | 侧车补 `matched_phrase`；结局行追加到校准/分类流；CORRECT 指代可解析时回填 corrected | 只读记录，不影响打分 | pending/confirmed/corrected 三态分离；未纠正不推定 confirmed |
| P2 注册表纯逻辑 | `exemplar_registry.py`：条目状态机、计数、快照、回滚；配套单测 | 不被分类器 import | 晋级/降级/退出条件可复现；损坏回落静态表 |
| P3 旁路对照 | 注册表 stable 短语在旁路对照打分；与静态基线逐轮比对 label、margin、abstain 分布 | 打分仍用静态表 | 对照报告无跨类误吸附；差异可逐条归因到短语 |
| P4 受控接入 | stable 短语只读进入打分；人工确认流程与回滚工具就位 | 分类器只读引用注册表 | 现有 intent 测试与 gate case 无漂移；可一键回滚 P0 基线 |

## 8. 测试与验收

### 8.1 单元测试（拟新增 `test_intent_exemplar_registry.py`）

1. 晋级：同短语同类别累计达标确认 + margin 达标 → provisional 转 stable。
2. 单次 corrected → 立即降级 provisional；再次 corrected → retired。
3. provisional 与 retired 短语不出现在 `stable_phrases`。
4. 无纠正信号保持 pending，不产生 confirmed 计数。
5. 注册表 JSON 损坏 / 缺字段 → 回落静态基线，不抛异常。
6. 快照版本可回滚；回滚后条目状态与计数复原。
7. 分类结局流与 `shadow` 写规则结局流字段互不串用。
8. `matched_phrase` 为空（abstain）时不产生短语归因。

### 8.2 回归验收

- 全量 `pytest tests -q`：基线 **837 passed / 22 skipped / 4 xfailed**，P4 接入后不得新增失败；skipped/xfailed 保持既存口径。
- 18 条 gate 标注 case 回归不漂移；字面判据固有漏判项维持登记状态，不为提升覆盖率改变保守方向。
- 侧车端到端：transcript 角色顺序与用户首条内容不被改动（沿用 `test_intent_sidecar.py` 既有断言口径）。

## 9. 风险与边界说明

- **信号稀薄风险**：真实对话中明确被确认的轮次少，confirmed 增长会很慢；这是保守方向的代价，不通过放宽确认条件换取样本量。
- **短语归属漂移**：同一写法在不同上下文可能属不同类别；注册表按「类别 + 短语」双键归属，跨类重复短语分别计数，不合并条目。
- **类别互吃**：`EXECUTE` 与 `CONTINUE` 边界本就模糊（见 `userintent.py` docstring）；低 margin 条目只留 provisional，不晋级，避免互相拉高分数。
- **与 conformal 的关系**：校准样本只依赖 `(probs, label)`，不依赖短语注册表；两者复用同一结局标签，但样本口径各自独立。
- **不提前做的结构拆分**：`cli.py`、`session.py` 大模块拆分沿用 review 结论——改动频繁触发回归时再拆，本轮不提前重构。

## 10. 与记忆侧的配套关系

- 记忆召回、证据归档、生命周期老化保留；结晶概念壳（融合权重、初步结晶阈值、活锚点演化）已于 **2026-12-18 按方案二移除**：`adaptive_crystallization.py` 删除，两个实体 token 相似度原语下沉至 `workspace_ops_3.py` 本地私有函数；env 开关 `LIQUID_AC_ENABLED` 与 `_try_adaptive_crystallization` 钩子一并撤除。
- 本设计不调用、不复用记忆结晶模块的任何函数或阈值。

## 11. 落地记录（2026-12-18）

### 11.1 已落地代码

| 设计阶段 | 落地内容 | 文件 |
|---|---|---|
| P1 结局记录 | 侧车补 `matched_phrase`；`record_turn` 追加分类结局行（pending/confirmed/corrected），与 shadow 流分文件 | `intent/sidecar.py`、`intent/exemplar_registry.py` |
| P2 注册表纯逻辑 | `PhraseEntry` 字段、快照/备份/回滚、晋级/降级/退出状态机、`stable_phrases` 候选集、损坏禁用回落静态基线 | `intent/exemplar_registry.py` |
| P4 受控接入 | 分类打分候选 = 静态 `EXEMPLARS` ∪ 注册表 stable；provisional/retired 不参与；`classify_detail` 返回 `matched_phrase` | `intent/userintent.py` |
| 测试 | 10 条注册表单测 + 侧车/分类器既有测试适配新字段 | `tests/test_intent_exemplar_registry.py`、`tests/test_intent_userintent.py` |

### 11.2 运行口径

- 开关：`LIQUID_INTENT_REGISTRY_DISABLE=1` 整体回落静态基线；注册表路径 `LIQUID_INTENT_REGISTRY_PATH`，结局日志 `LIQUID_INTENT_OUTCOME_LOG`。
- 状态文件：`liquidloop-state/intent_exemplar_registry.json`（条目表 + 版本备份 `*.v<n>.json`）、`intent_exemplar_outcomes.jsonl`（结局追加流）。
- 回归实跑：**847 passed / 22 skipped / 4 xfailed**，0 失败；pyflakes 干净。

### 11.3 未落地（边界保留）

- P3 旁路对照报告（静态表 vs 注册表逐轮 label/margin/abstain 分布比对）未单独实现模块；当前注册表仅 stable 条目进入打分，临时条目不参与，对照需求出现时再补。
- 人工确认入表入口目前为 `add_entry(...)` 代码调用；CLI 命令未开放。
- 晋级门槛 `PROMOTE_MIN_CONFIRMED=3` / `PROMOTE_MIN_MARGIN=0.10` 为默认值，待真实结局日志积累后标定。
