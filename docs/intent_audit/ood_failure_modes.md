# 意图引擎 OOD 失效模式目录（2026-12-12 · 当前代码基线复核）

- 上游审计：`experiments/intent_engine/audit_20261212/REPORT.md`（§4.1 原型字面碎片误吸、§4.2 头路径多数类塌缩 / reset 零样本、§4.3 保形空集与 ask 口径）。
- 复核口径：逐条回到当前代码基线（`liquid_loop/intent/userintent.py`、`liquid_loop/intent/conformal.py`、`liquid_loop_orchestrator/intent_plan.py`）核对触发条件、错误输出、归因、规划层兜底与残余风险；**不照搬审计旧结论**——审计运行时（commit `49b574e`）记录的空集 → reject，在当前工作区代码里已被规划层降级为 ask（见 §3 FM-06、FM-07）。
- 硬边界（与任务书一致）：不改 `live/head.npz`、不重训头、不改标签集合、不调高 `OOD_MIN_SIMILARITY`；不修改生产派发逻辑；策略改动只写进 §4「后续候选」。
- 范围标注：
  - **模型 / 样本限制**：分类器原型覆盖、头训练分布、标签样本量造成，本包代码修复范围之外，需后续补样本 / 重训 / 校准。
  - **规则层可承接**：可由 `intent_plan` 规则、澄清口径、边界裁定表在后续步骤承接；本包只记录现状，不落地新护栏。

## 0. 基线事实（可核）

| 事实 | 代码 / 数据锚点 | 复核结果 |
|---|---|---|
| 生产分类路径走原型相似度 softmax，不加载线性头 | `intent_plan.classify_turn` → `userintent.classify`；`grep head.probs / head.load` 在 `liquid_loop/`、`liquid_loop_orchestrator/` 无命中；`head.npz` 仅被 `experiments/intent_engine/train_head.py` 使用 | 成立。头路径是离线实验路径，不在运行时派发链路上。 |
| 训练标签 118 条中 `reset` 样本数为 0 | `experiments/intent_engine/live/intent_labels.jsonl`（剔除 `_meta` 行） | 成立：execute 40、source 29、confirm 13、correct 11、query 10、discuss 5、continue 5、expand 3、meta 2、reset 0。训练集 execute 占 33.9%。 |
| 头产物类别表含 reset（10 类），但 reset 行零样本 | `experiments/intent_engine/live/head.npz`；`classes` 含 `reset`，reset 偏置 `b[reset] ≈ -2.594` | 成立。结构上头可以输出 reset 列，但训练信号为 0，OOD 上实测 26 句 reset 命中 0 次。 |
| OOD 原型相似度分支已接线，阈值保持 0.0 不触发 | `intent_plan.py` L93–L95 `OOD_MIN_SIMILARITY = 0.0`；L374–L387 计算 `prototype_similarity` 并置 `ood_low` | 成立。余弦相似度为归一化向量点积，取值区间约 [-1, 1]；阈值 0.0 时 `max_sim < 0.0` 几乎不成立，分支记录分数但不触发澄清。 |
| 规划层把 conformal 的 reject 降级为 ask | `intent_plan._conformal_decision` L323–L332：`decision = "ask" if raw == "reject" else raw` | 成立。审计 tsv 记录的 13 条空集 → reject 是旧运行结果；当前 `conformal.decide(())` 本身也已返回 `ask`（见 FM-06）。 |
| 未传 qhat 时保形集合不生成，退回 margin / 熵兜底 | `_conformal_decision` L323–L324：`qhat is None` → `{"status": "uncalibrated"}` | 成立。 |

## 1. 失效模式目录表

类别缩写：
- **P** = 原型路径（`userintent.classify`，余弦原型均值 + 温度 softmax）
- **H** = 线性头路径（离线实验，`head.fit` + `head.probs`；生产未接线）
- **C** = 保形动作口径（`conformal.predict_set` / `decide` 与规划层适配）

| 模式 ID | 类别 | 触发句例（审计 26 句 / 台账） | 观察到的错误输出（当前基线复核） | 归因 | 规划层现有兜底 | 残余风险（非本次目标） | 后续候选动作 | 范围归属 |
|---|---|---|---|---|---|---|---|---|
| FM-01 | P · 超短句无句法，字面碎片命中原型 | `落地`；`嗯` | `落地` → confirm（confirm 原型 `批准落+蒸` 含「落」字；当前复核 top1=confirm 0.351）；`嗯` → reset（top1=reset 0.395，分布近均匀，max prob 低） | 原型是 exemplar 均值向量；超短句缺少句法与语义对象，相似度被单字 / 字符碎片牵引；温度 0.05 放大微小差距 | 低置信度 `confidence < CLARIFY_CONFIDENCE(0.5)` 触发澄清；margin / 熵兜底在 `_ambiguity_clarification` 内；规则兜底 `_RULE_FALLBACK` 仅在语义分类抛异常时启用 | 原型本身的覆盖与词表设计问题；短句零指代在单句口径下不可解，需上下文通道（pending）补证据 | 规则层可在短语集合内补短句裁定表；原型 exemplar 扩充 / 去碎片属模型侧后续步骤；多轮上下文由 `classify_turn` 的 pending 短语通道承接 | 模型 / 样本限制为主；短语规则属规则层可承接 |
| FM-02 | P · source 原型误吸「看看 / 这个」类正常指令 | `帮我看看这个报错` | → source（top1=source 0.228，correct 0.212 紧随；审计真值 execute） | source 原型含 `这个链接你看一下`、`上传了一个文件 你看看`；「看看 / 这个」碎片与非投料指令字面最近 | 无标签级兜底；能力细化规则 `_CAPABILITY_RULES` 不改变意图标签；澄清由低置信 / margin 触发 | 投料类原型会持续误吸含「看看这个」的排错、查询指令；标签误判会传导到能力标签（research-ingest）与出价 | 规则层可加「链接 / 文件 / 抖音 / 复制打开」投料硬标记前置判定，无标记不进 source；原型 exemplar 去碎片属模型侧 | 规则层可承接（硬标记前置）；原型覆盖属模型限制 |
| FM-03 | P · confirm 原型只覆盖短词，句长一变即漂 | `收到，就这么办`（审计真值 confirm） | → continue（top1=continue 0.241，confirm 0.190） | confirm 5 条原型全部 ≤6 字短词；较长认可句在原型均值空间向 continue / reset 漂移 | pending 上下文存在时 `_CONFIRM_PHRASES`（好 / 好的 / 接受 / 批准 / 确认 / 同意）可把短语绑定为 confirm；无 pending 时走语义原型 | 认可类长句、口语化确认无法被原型稳定识别；与 FM-01 同源（原型样本短、句式单一） | 规则层可在确认短语集合补「就这么办 / 收到」类表达；扩充 confirm 句式样本属样本侧 | 规则层部分可承接；样本覆盖属模型限制 |
| FM-04 | P · correct 原型只覆盖「不是…是…」句式，非该句式异议判不进 | `这个方案我不太认同 换个思路`（审计真值 correct） | → discuss（top1=discuss 0.486，correct 0.178） | correct 4 条原型同构（否定 + 更正对象）；表达「不认同、换思路」的异议句缺少原型近邻 | 无标签级兜底；低置信 / margin 触发澄清，不纠正标签 | 异议 / 否定类表达被归入 discuss；correct 样本本身仅 11 条，句式多样性不足 | 规则层可补异议标记词表；correct 句式样本扩充属样本侧（REPORT §5.3「连续修正链」缺口） | 规则层部分可承接；样本覆盖属模型限制 |
| FM-05 | P · execute 原型吸「全部 / 全量」碎片；discuss 原型抢 query 的「能不能」 | `全部按你说的来`（真值 confirm）→ execute（top1=execute 0.289）；`能跑吗`（真值 query）→ discuss（top1=discuss 0.281，reset 0.248，query 0.139） | 同左 | execute 原型含 `这些方向全量执行`、`你帮我全部设置好`，「全部」碎片牵引；discuss 原型 `这个方案可行吗` 与 query 的「能不能 / 能…吗」在向量空间相邻 | pending 上下文短语通道可承接确认 / 继续；无 pending 时仅低置信澄清 | 全量 / 全部类确认句被读成执行；可用性询问被读成判断征询；边界与 REPORT §2.4 的 execute~expand、discuss~query 分歧同源 | 规则层可按句法（认可副词 + 方案指称）区分 confirm / execute；query / discuss 判定词表细化属规则层；原型样本扩充属模型侧 | 规则层可承接；样本覆盖属模型限制 |
| FM-06 | C · 旧审计口径：OOD 句保形集合为空 → 静默 reject；当前基线已改为空集合 → ask | 审计 tsv：13 条 `set_size=0`，旧运行 `actual_action=reject`；例 `别弄了 停一下`、`为什么又失败了`、`你觉得先做A还是先做B` | 旧运行：空集 → reject（「不确定就不吭声」）。当前代码复核：`conformal.decide(())` 返回 `ask`；`_conformal_decision` 再把任何 `reject` 降级为 `ask`，空集合与多候选均落澄清 | 旧归因：marginal 口径只需 `p ≥ 1−q̂` 进集合；OOD 句各类概率均低于阈值时集合为空。口径设计层面：边际覆盖对 OOD 输入不保证集合非空 | **已接守卫**：① `decide(empty) → ask`（`conformal.py` L100–L101）；② 规划层 `reject → ask` 降级（`intent_plan.py` L331）；③ 空集合 / 多候选 → ask，单候选 → act（`_conformal_decision` L319–L332） | 空集在 OOD 上仍高频出现（审计 13/26）；兜底只保证「交回澄清」，不保证标签正确；边际覆盖在对话相邻轮次上偏乐观（`coverage_note`）；未传 qhat 时不生成集合（FM-07） | 后续候选：条件覆盖（逐类）替代边际覆盖；APS 自适应口径评估；校准集泄漏 / 重复样本治理（REPORT §6.1 / §6.2）；OOD 句候选集合生成策略。本包不实现 | 口径设计 / 样本校准限制；规划层兜底已落地 |
| FM-07 | C · 未传 qhat（无校准集 / 样本不足）时保形集合不启用，退回 margin / 熵兜底 | `plan(..., qhat=None)`；或校准样本过少导致 `qhat=inf` | `_conformal_decision` 返回 `status=uncalibrated`，不含 `set` / `decision`；澄清判定只走 `confidence`、`margin`、`entropy`、授权级别、OOD 相似度 | 口径设计：无校准样本不应给覆盖率承诺；`calibrate` 样本不足返回 `inf`，`predict_set` 退化为全集 | **已接守卫**：uncalibrated 状态显式记录于 `plan_obj.context["conformal"]`；margin / 熵兜底在 `_ambiguity_clarification`；`qhat=inf` 时 `predict_set` 返回全部类别（`conformal.py` L76–L77） | 无校准集环境下保形口径不提供任何拒识保证；低置信阈值（0.5）与 margin / 熵阈值是启发式，未经校准 | 后续候选：上线前在可交换样本上完成 split conformal 校准；样本量与覆盖率口径复核。本包不接新阈值 | 口径设计 / 校准限制；规划层现状守卫已落地 |
| FM-08 | H · 头在 OOD 文本上向多数类 execute 塌缩 | 审计 26 句：`为什么又失败了`、`你觉得先做A还是先做B`、`记录一下这次教训`、`算了 不做了` 等；离线复核：26 句头 top1 分布 execute 17、confirm 3、source 2、correct 2、continue 1、query 1（execute 占 65.4%，训练集 execute 仅 33.9%） | 头 top1 集中塌向 execute；非执行类意图被多数类覆盖 | 样本分布：118 条标注 execute 占比最高；softmax 回归在小样本 + 512 维下对未见分布泛化弱，OOD 嵌入上决策边界偏向高频类；标签噪声与边界分歧（REPORT §2.4）进一步放大多数类偏差 | **生产链路不加载头**，故该塌缩不进入当前派发；若后续切头，规划层澄清兜底（低置信 / margin / 熵 / conformal ask）是唯一防线，不纠正标签 | 头一旦上线，多数类塌缩会直接传导到能力标签与出价；审计头路径动作命中仅 34.6%（9/26）；头与原型在少数类上的能力此消彼长（REPORT §4.2 末段） | 后续候选：补少数类外部样本（REPORT §5.3）；类别平衡 / 类权重；条件覆盖；头上线前必须通过 OOD 回放评测。本包不重训、不改 `head.npz` | 模型 / 样本限制（头路径离线）；规则层无法在不改模型前提下纠正头输出 |
| FM-09 | H · reset 训练样本为 0，头结构上无法可靠输出 reset | `别弄了 停一下`、`算了 不做了`（审计真值 reset）；头复核 26 句 reset 命中 0 次；原型在这两句正确（reset prob 0.815 / 0.839） | 头把两句塌向 execute（审计 tsv：`别弄了 停一下` head=execute；`算了 不做了` head=execute） | 样本分布：reset 标签行数为 0；该类在头权重上只有偏置与正则化先验，无梯度信号；偏置 `b[reset] ≈ -2.594` 压低输出 | 规划层对标签 `reset` 强制 `needs_clarification`，授权级别 `irreversible`、不可委派（`_POLICY["reset"]`、L396–L397、L404–L405）；原型路径在上述两句正确识别 reset；规则兜底 `_RULE_FALLBACK` 含 reset 关键词（算了 / 不用了 / 放弃 / 停 / 中止），仅语义分类异常时启用 | 头路径若上线，reset 撤回 / 中止指令可能被当执行动作派发；原型对 reset 的识别依赖 exemplar 相似度，未见句式仍可能漏；reset 语义常伴随不可逆副作用，误判代价高 | 后续候选：从外部来源补撤回 / 中止样本到最低量级后再评估；reset 规则裁定表（见 `label_boundary_rules.md` §5，当前不定义词表规则）；头上线前单独回放 reset 用例。本包不补样本、不调头 | 模型 / 样本限制；规划层 reset 澄清守卫已落地 |
| FM-10 | C · OOD 原型相似度分支已接线但阈值 0.0，不触发澄清 | 任意 OOD 句（离线复核：`随便一句奇怪的外星话 xyzqw`，max sim 0.539） | `plan_obj.context["ood"]` 记录 `top_label`、`max_similarity`、逐类分数；`ood_low = max_sim < 0.0` 恒为 False，不向 `needs_clarification` 追加 `ood_similarity` 理由 | 口径设计：阈值无校准样本前保持 0.0（`intent_plan.py` L93–L95 注释）；余弦相似度未经 OOD / ID 分布分离标定，贸然设阈值会误杀 in-distribution 短句 | 分支完整接线：matcher 可用时计算 `prototype_similarity`；matcher 缺失时 `ood = {}`（已有测试 `test_ood_empty_when_matcher_absent`）；其他澄清通道（置信、margin、熵、conformal、授权级别）独立生效 | OOD 句在相似度维度上当前不提供任何额外拒识信号；阈值校准需要 ID / OOD 标注样本分离，属后续校准步骤；相似度分数本身受原型覆盖质量（FM-01～FM-05）影响 | 后续候选：在分离样本上标定相似度阈值并回填 `OOD_MIN_SIMILARITY`；评估分簇阈值（少数类单独标定）。本包不调高阈值、不触发新护栏 | 口径设计 / 校准限制；现状接线已落地 |

## 2. 分类汇总

### 2.1 按路径分类

| 路径 | 模式 ID | 数量 |
|---|---|---:|
| P · 原型字面碎片误吸 | FM-01, FM-02, FM-03, FM-04, FM-05 | 5 |
| H · 头多数类塌缩 / reset 零样本（离线实验，生产未接线） | FM-08, FM-09 | 2 |
| C · 保形动作口径（空集、uncalibrated、OOD 阈值现状） | FM-06, FM-07, FM-10 | 3 |
| **合计** | | **10** |

### 2.2 按范围归属分类

| 归属 | 模式 ID | 说明 |
|---|---|---|
| 模型 / 样本限制（本次代码修复范围之外） | FM-01, FM-03, FM-04, FM-05, FM-08, FM-09 | 原型覆盖、头训练分布、少数类样本量、标签噪声造成；需补样本 / 重训 / 校准 |
| 规则层可在后续步骤承接（本包只记录现状） | FM-02, FM-03, FM-04, FM-05 | 硬标记前置、短语 / 判定词表、句法区分；不改原型与头 |
| 口径设计 / 校准限制（规划层现状守卫已落地） | FM-06, FM-07, FM-10 | 空集 → ask、uncalibrated 退回、OOD 阈值休眠；后续做覆盖口径与阈值校准 |

> 注：FM-03 / FM-04 / FM-05 同时含规则层可承接部分与样本限制部分，归属按主归因拆分记录；不重复计入合计。

### 2.3 规划层兜底状态对照

| 失效模式 | 标签级兜底 | 澄清 / 降级守卫 | 守卫代码锚点 |
|---|---|---|---|
| FM-01 短句碎片 | 无 | 低置信 + margin / 熵 | `classify_turn`、`_ambiguity_clarification`、`_ambiguity_metrics` |
| FM-02 source 误吸 | 无 | 同上；能力细化不改标签 | `_refine_capability`、`_CAPABILITY_RULES` |
| FM-03 confirm 短句漂移 | pending 短语通道 | 低置信 + margin / 熵 | `_CONFIRM_PHRASES`、L205–L211 |
| FM-04 correct 句式漏判 | 无 | 低置信 + margin / 熵 | `_ambiguity_clarification` |
| FM-05 execute / discuss 碎片 | pending 短语通道 | 低置信 + margin / 熵 | `_CONTINUE_PHRASES` / `_CONFIRM_PHRASES` |
| FM-06 空集旧 reject 口径 | — | 空集 → ask；reject 降级 ask | `conformal.decide` L100–L101；`_conformal_decision` L331 |
| FM-07 未校准退回 | — | uncalibrated 状态记录；margin / 熵兜底；qhat=inf 返回全集 | `_conformal_decision` L323–L324；`predict_set` L76–L77 |
| FM-08 头多数类塌缩 | 生产未加载头 | 若切头，澄清通道为唯一防线 | `classify_turn`（不引用 `head`） |
| FM-09 reset 零样本 | reset 标签强制澄清 + irreversible + 不可委派 | 原型路径可识别 reset；规则兜底仅异常时启用 | `_POLICY["reset"]`、L396–L397、L404–L405；`_RULE_FALLBACK` |
| FM-10 OOD 阈值休眠 | — | 分数记录；阈值 0.0 不触发 | L93–L95、L374–L387 |

## 3. 与审计旧结论的对账（防照搬）

1. **空集动作**：REPORT §4.3 / §6.5 记录「13 条空集 → reject、ask 零次」，那是审计运行时（`49b574e`）的离线口径。当前工作区：`conformal.decide` 空集返回 `ask`（不再返回 `reject`）；`intent_plan._conformal_decision` 再把 `reject` 降级为 `ask`。**生产规划链路上不存在空集静默 reject**；残余问题是 OOD 句空集仍高频（标签正确性不被兜底纠正），见 FM-06。
2. **头路径位置**：REPORT §4.2 描述的塌缩与 reset 零样本属实（离线复核 26 句 execute 17、reset 0），但 `head.npz` 不被 `liquid_loop/` 或 `liquid_loop_orchestrator/` 任何生产模块加载；FM-08 / FM-09 的风险是「后续切头时」的前置风险登记，不是当前派发行为。
3. **原型 7 条误判**：在当前工作区用同一 matcher 复核，7 条 top1 与审计 §4.1 记录逐条一致（FM-01～FM-05 表内「当前基线复核」列），说明原型路径失效模式仍成立；归因为 exemplar 均值 + 单字碎片牵引，不是头问题。
4. **OOD 相似度**：审计未单独列条目；当前代码已补 `prototype_similarity` 通道，但阈值保持 0.0（FM-10）。测试锁定「分支记录分数、阈值不触发」的现状，不在本包调高阈值。

## 4. 后续候选（本包均不实现）

1. **数据治理（先于扩标）**：清校准集原型原话泄漏与重复文本（REPORT §6.1 / §6.2）；多意图句单标签裁定规则落地（`label_boundary_rules.md` §4 R4）。
2. **覆盖口径**：边际覆盖 → 条件（逐类）覆盖；评估 APS 自适应口径；OOD 输入下集合非空策略复核。
3. **样本补充**：reset、expand、discuss、meta、correct 五类外部来源样本（REPORT §5.3），达到最低量级后再评估原型 / 头改进；不在本语料内继续抽样。
4. **规则层承接**：投料硬标记前置判定；确认 / 异议 / 可用性询问的短语与句法规则；pending 上下文通道扩展。规则改动需另走策略提案，不与本失效模式目录混改。
5. **头上线前置条件**：OOD 回放评测（含 reset 专项）、类别平衡评估、校准集可交换性复核；未通过前保持生产原型路径。
6. **OOD 阈值校准**：分离 ID / OOD 样本标定 `prototype_similarity` 阈值，回填 `OOD_MIN_SIMILARITY`；分簇阈值备选。

## 5. 复跑锚点

- 原型分类复核：`liquid_loop.intent.userintent.classify(text, matcher)`；相似度：`prototype_similarity(text, matcher)`。
- 保形决策：`liquid_loop.intent.conformal.calibrate / predict_set / decide`；规划适配：`liquid_loop_orchestrator.intent_plan._conformal_decision`。
- 头产物（只读，不改）：`experiments/intent_engine/live/head.npz`；训练脚本：`experiments/intent_engine/train_head.py`。
- 审计底账：`experiments/intent_engine/audit_20261212/predicted_vs_actual.tsv`、`truth26.tsv`、`REPORT.md`。
- 配套台账：`docs/intent_audit/label_boundary_leakage.md`、`docs/intent_audit/label_boundary_rules.md`。
