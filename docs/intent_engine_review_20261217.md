# 意图识别引擎代码 Review（2026-12-17）

## 0. 元信息

- 仓库：`/Volumes/Fishbook/液环/liquidloop-core/`；代码 `liquid_loop/intent/`、编排适配 `liquid_loop_orchestrator/intent_plan.py`。
- 方法：通读 18 个 intent 模块源码 + 编排适配层；对分类器、判定链路做 live probe；用 import 引用关系核对运行时接线；测试基线 `783 passed / 22 skipped / 4 xfailed`（本轮复跑 plan + conformal 61 passed，无新增失败）。
- 约束：铁律零 LLM、零向量运行时依赖；本 review 只判现状，不改代码；提的补强方向不引入外部权重依赖。

## 1. 总体判断

**结论：模块边界和可审计性是合格的，但引擎整体停在「离线原型集合」状态——分类与判定链路没有接入实际运行时循环；判据是字面表层匹配；评测样本薄且校准未闭环。**

三层划分（perception 感知 / cognition 认知 / analysis 分析）本身清晰，信号与结论分离，每条判定留 reason/evidence 可复核；保守方向正确（宁可漏判不误删）。问题不在分层设计，在于：

1. **接线断链**：`intent` 包与 `intent_plan` 侧车只被 tests/experiments 引用，CLI 实际循环 `freehand_local` 不调用任何意图模块。
2. **判据浅层**：分类器拿不到上下文；零相似度平局按枚举序破；同义词归一未进入判定路径；句法结构（否定、纠正、条件）无抽取。
3. **评测不闭环**：基准样本量小；保形预测无校准数据；影子判定的 outcome 没有自动回灌，阈值无法用真实分布重标定。
4. **死代码与文档漂移**：bge 时代线性头、空原型缓存、命名残留；词表在四处重复维护。

## 2. 接线现状（import 引用关系取证）

| 模块/符号 | 运行时消费方（liquid_loop 内，排除 tests/experiments） | 状态 |
|---|---|---|
| `userintent.classify` | 仅 `intent_plan.classify_turn`；`intent_plan` 自身无运行时 importer | 离线 |
| `analysis.analyze` | 仅 `shadow.observe`（analyze 引擎分支） | 离线观察 |
| `gate.gate` | 仅 `shadow.observe`（默认 gate 引擎） | 离线观察 |
| `conformal.calibrate / predict_set / decide` | 无 liquid_loop 内消费方 | 离线 |
| `intent_plan.plan / OrchestratorCore.enqueue_plan / arbitrate_plan` | 无 liquid_loop 内调用方，仅 tests 引用 | 离线 |
| `matcher.StructuralMatcher` | `rar.py:290`（召回相似度，非意图分类） | 召回旁路 |
| `normalize.normalize` | `rar.py:310`（召回旁路）；未进 gate/matcher/analysis | 旁路 |
| `shadow.observe` | `workspace_ops_1.py:235`（写入旁挂，只记 jsonl，不回灌决策） | 观察层 |
| `request_profile.profile_request` | `junshi_landing.py:21`（本轮新增只读包装） | 单点接线 |
| CLI 实际循环 `freehand_local.py` | grep `intent / classify / plan / gate` 零命中；CLI 命令 `junshi-freehand`（`cli.py:1537`）直接 import `freehand_local` | 未接意图层 |

> 关键区分：`workspace_models.auto_classify`（锚点生命周期 high/medium/low）与 `session.classify_goal_relation`（目标延续/强化/冲突/新目标）是另外两套独立分类，不属于本引擎，但与意图层共享重复短语信号，见 B9。

## 3. Findings

### A. 接线与定位（P0）

**A1. 对话意图分类器未接入运行循环**
- 证据：`userintent.classify(text, matcher)` 被 `intent_plan.py:485` 调用；`intent_plan` 在 `liquid_loop` 内无任何 importer；`freehand_local.py` 全文无意图引用。
- 影响：十类意图（execute/continue/confirm/…）的判定结果不会进入真实会话的路由、澄清或授权判断；代码形态像生产模块，实际是离线被测对象。
- 建议：先做定位决策——(a) 作为只读侧车接入 `freehand_local` 每轮首步；或 (b) 在文档与模块 docstring 明确标注「离线研究资产，不参与运行时决策」。当前模糊状态本身就是认知风险。

**A2. 记忆覆写判定链路只挂在影子层，不回灌决策**
- 证据：`shadow.observe` 内部按 `LIQUID_INTENT_ENGINE` 选 `gate.gate`（默认）或 `analysis.analyze`；结果写 `intent_shadow.jsonl`；`backfill` 靠外部补 outcome。
- 影响：gate/analysis 的判定不影响真实写入合并/跳过/覆盖；覆写安全闸门在线上并未生效，只在日志里可复盘。

**A3. 保形预测未接澄清流程**
- 证据：`conformal.decide` 返回 `ask / act / reject`，但无调用方；仓库无生产校准样本集（`calibrate(samples, alpha)` 需要 `[(probs, label)]`）。
- 影响：预测集合大小带来的不确定性分级是空转；`decide` 的 `max_ask` 是候选标签集合大小阈值，与「追问次数」无关，命名易被误用。

**A4. 编排侧车（IntentPlan / TaskContract / 授权 / 出价）离线**
- 证据：`tests/test_intent_plan.py` mock `classify_turn` 后驱动 `plan`；`OrchestratorCore` 方法在 `liquid_loop` 内无调用方。
- 影响：能力声明、授权级别、候选出价这条 L1→L2 契约链路没有运行时入口。

### B. 判据深度（P1）

**B1. 分类器本体拿不到上下文，与设计自述矛盾**
- 证据：`userintent.py:128` `classify(text, matcher=None)` 无 ctx 入参；模块 docstring 明确写「判定依据只能是上下文与语用，不是句子内容」。上下文承接在 `intent_plan` 层用 `_CONTINUE/_CONFIRM/_EXPAND_PHRASES` 短语表另做前置判断，分类器本体看不到历史轮次与 pending。

**B2. 零相似度退化为均匀分布，平局按枚举序破**
- Live probe：`"A"`、`"嗯"`、`"可以"` 各类相似度全 0，softmax 后每类 0.100，top1 落到枚举序首位 `execute`；`classify` 输出的 probs 不带零相似度/拒识标志（`prototype_similarity` 另算，未并入返回）。
- 影响：无对象短句被静默归到 execute，而非 abstain；下游若按 top1 执行会误触发动作。

**B3. 温度写死，置信度与证据强度脱钩**
- 证据：`userintent.py:117` `TEMP = 0.05` 无校准来源说明；probe 中相似度 0.615 即可压出高置信 top1。softmax 只做排名放大，不产出可校准的概率。

**B4. 否定/纠正句法无结构抽取**
- 证据：`CORRECT` 类别靠 exemplar 最大字面 Dice 命中；`"不是…而是…"`、`"不对，我是说…"` 的纠正结构没有标记位；感知层 `is_imperative` 只看句首两字。

**B5. 同义词归一未进入覆写判定路径**
- 证据：`matcher.skeleton` 只调 `semantic._prep`（剥出处块/模板），不调 `normalize`；`gate`、`analysis` 同样无 normalize 引用。`normalize` 的技术同义词表（staging/预发布、commit/提交 等）只在 `rar.py` 召回旁路生效。
- 影响：跨同义写法的规则对在覆写判定里仍会字面塌陷，与 matcher docstring 承认的 C7/C16 漏判叠加。

**B6. 取值槽词表封闭，bigram Dice 对改写天然无交集**
- 证据：`matcher.py:71` `_VALUE_SLOT` 只含日志级别、布尔、开关词；环境名、端口、文件名、路径等枚举槽不抹槽；字符 bigram 对整套换措辞的句子交集接近 0（作者已在模块 docstring 标为零依赖的确定损失 C6/C7/C16）。

**B7. cognition.bind 权重写死，兜底分支空转**
- 证据：`cognition.py:78` 权重 `0.45 norms / 0.35 strong / 0.20 content`；`analysis.py:126` 无候选分支 `bind(sig, candidates or [])` 收到空列表，绑定兜底实际不产出候选；cognition 无专属测试。

**B8. analysis 异常分支基本死代码**
- 证据：`analysis.py:104` 只捕 `FileNotFoundError / ImportError`；`StructuralMatcher` 无状态、无文件加载，不会抛这两类异常；源码注释编号 ①②③ 重复出现两次。

**B9. 四套分类信号分裂，短语表四处重复维护**
- 重复位置：`lexicon.py:27` DEIXIS/继续；`context.py:24-31` CONTINUE/SAME；`coupling_gate.py:13-17` CONTEXT_PHRASES；`intent_plan.py:153-161` 三套短语表。同一批承接短语在四处各自增删，漂移风险高。共享特征（signals、实体、上下文快照）没有统一层供分类器复用。

### C. 评测与校准（P1）

**C1. 基准样本量薄，无独立 held-out 集**
- 记忆覆写基准 18 case（`__init__.py` docstring：62 对清洗剩 8 对、人工复核真改写约 3 对）；对话意图 exemplar 每类 4–6 条；准确率只在 experiments 离线脚本跑出，无独立留出测试集。

**C2. 保形预测前提不满足且未声明到调用方**
- `conformal.py:14-17` 自述：对话相邻轮次成簇、不满足 exchangeability，流式使用时名义覆盖率偏乐观；该 note 只有 `coverage_note()` 文本，未进入任何运行时决策记录。

**C3. 影子 outcome 闭环缺自动采集**
- `shadow.py` 开头注明缺口：日志只有「判了什么」，没有「判得对不对」，阈值只能靠手写 case 调；`backfill` 记录存在，但没有从后续写入/撤销事件自动推导 confirmed/rejected 的链路。

**C4. 测试覆盖缺口（无专属测试文件）**

| 模块 | 专属测试 | 间接覆盖来源 |
|---|---|---|
| `cognition.py` | 无 | analysis/shadow 链路 |
| `matcher.py` | 无 | gate、anchor_analysis 测试 |
| `userintent.py` | 无 | anchor_analysis.match_row |
| `lexicon.py` | 无 | perception/gate 测试 |
| `head.py` | 无 | 仅 experiments + conformal 测试 import |

### D. 死代码、依赖与文档漂移（P2）

**D1. `head.py` 为 bge 时代 numpy softmax 线性头，生产无 import**
- 引用方：`experiments/intent_engine/train_head.py`、`audit_20261212/labelnoise.py`、`tests/test_intent_conformal.py:17`；`pyproject.toml` 因此保留 `numpy>=1.26`（标注为 experiments 依赖）。若移除 head，需同步迁移该测试。

**D2. shadow docstring 描述漂移**
- `shadow.py:31-35` 仍写「每次写入多一次向量编码（单条约 20–50ms）」；现判定链路已无 embedding，observe 只做字面比对，耗时描述失效。

**D3. 命名残留易误读**
- `semantic.py:98` `semantic_available()` 恒返回 False；`context.resolve_semantic` 实现是字面 bigram Dice 排序，不含语义模型；`userintent.prototypes()` 空实现 + `_PROTO` 缓存 dict 残留未使用。

### E. 健壮性小项（P2）

- **E1 子串误命中**：`perception._hits` 用 `w in text`；lexicon NORM 含单字词（应、才、全、需），短词会被子串命中。
- **E2 实体抽取无语义边界**：`context.entity_spans` 按字符 run 切段；纯中文片段被判 `self_zh` 弱推断，docstring 自述真实语料占 56%。
- **E3 追加判定纯子串包含**：`gate.is_append` 用 `c in new` 匹配子句，标点/空白差异会漏判。
- **E4 画像标记词同为子串匹配**：`request_profile._MARKERS` 按词面子串命中，方向保守（漏标优于误标），但需在调用方知晓其边界。

## 4. 保留项（不是问题，review 不推翻）

1. 感知/认知/分析三层边界：感知只出信号不下结论，认知出绑定与 margin，分析出动作帧；证据字段可逐条复核。
2. 保守方向：判不准返回 None / insufficient，不硬猜；漏判只多留冗余，误判才静默丢记忆。
3. 零外部权重：运行时路径无模型、无向量；词表与阈值变更都能落到 case 回归。
4. 影子层 fail-open：observe 吞掉全部异常，不阻塞真实写入；弱解指显式标 `weak`，不冒充强证据。
5. `request_profile` 只读边界：不判类别、不绑记忆、不生成提示词，与感知层方向一致。

## 5. 优先级路线（小步、不违背零依赖铁律）

**P0（先定定位，再谈深度）**
1. 明确 `intent` / `intent_plan` 定位：接入 `freehand_local` 作为只读侧车，或标注离线资产；消除「像生产、实离线」的模糊。
2. 影子 outcome 自动回灌：从后续写入/撤销事件推导 confirmed/rejected，沉淀可重标定的判定样本。
3. 分类器加拒识出口：零相似度时返回 abstention 标志与 top2 margin，不按枚举序静默归类。

**P1（判据与评测补强，仍纯字面）**
4. `classify` 增加 ctx 入参；承接短语表收敛为单一共享词表模块，四处引用改为导入。
5. `normalize` 接入 matcher/gate 预处理路径；补 cognition、matcher、userintent 专属测试。
6. 扩对话意图留出集；conformal 若保留，先补校准样本并把 coverage_note 带进决策记录。

**P2（清理与架构）**
7. 评估移除 `head.py` 与 numpy experiments 依赖；修 shadow/semantic/prototypes 文档与命名漂移。
8. 抽取统一特征层（signals + entities + context snapshot），供对话意图、记忆动作、目标关系三类分类器复用；显式写出 taxonomy 之间的映射表。

## 6. 本轮未改动声明

Review 只读取源码与运行 probe，未修改 `liquid_loop/`、`liquid_loop_orchestrator/` 下任何文件；测试基线沿用已跑通的 783 passed / 22 skipped / 4 xfailed。

## 7. 整改记录（2026-12-17）

测试基线：整改前 783 passed / 22 skipped / 4 xfailed；当前 **836 passed / 22 skipped / 4 xfailed**，无失败。

### 第一轮：分类器加固 + 专属测试

**已落地**
1. **P0-3 拒识出口**：`userintent.classify_detail(text, matcher)` 返回 `label / probs / top_score / margin / abstain`；`top_score == 0`（与全部 exemplar 无词面重合）时 `abstain=True`。`classify()` 的返回形状与行为保持不变，旧调用方零改动。
2. **P1-5 专属测试补齐**：`test_intent_userintent.py`（6）、`test_intent_matcher.py`（11）、`test_intent_cognition.py`（6）、`test_intent_lexicon.py`（3），共 26 条；覆盖概率形状、确定性、拒识、Dice 对称性、取值槽骨架、三态守卫、绑定排序与证据、词表不变量。
3. **内部重构**：softmax 抽为 `_softmax`，`classify` 与 `classify_detail` 共用；无行为漂移。

**可调用性核验（Step 7 三项）**：模块导入成功；`classify_detail` 签名 `(text: str, matcher=None) -> dict`；零重合句实调 `abstain=True`，exemplar 句「继续」实调 `abstain=False / label=continue / top_score=1.0`。

### 第二轮：P0-1 只读侧车接入 freehand_local（方向 A，已拍板）

**已落地**
4. **侧车模块**：`liquid_loop/intent/sidecar.py::observe_turn(text)` 输出 `label / abstain / top_score / margin`；分类器异常降级为 `sidecar_error` 记录，不抛给主循环。
5. **主循环接线**：`LocalSession.run` 在任务消息就绪后调用 `_observe_intent(task)`，记录到 `session.intent_sidecar` 与 journal `intent_sidecar`。侧车只读：不改写 transcript、不追加消息、不触发工具、不参与派发决策；导入失败返回 `None`，循环照常运行。
6. **集成回归**：`test_intent_sidecar.py` 5 条，含会话端到端——断言 transcript 的角色顺序与首条 user 内容不被侧车改动，journal 存在 `intent_sidecar` 记录。实调 probe：任务「继续把调研结果汇总」→ `label=continue / abstain=False / top_score=0.222`；transcript 角色 `system / user / assistant`，无侧车注入消息。

**边界说明**：`abstain` 标记目前只记录、不触发澄清兜底；派发消费属规划层后续动作，本轮保持只读。

### 第三轮：P0-2 闭环 + P1 判据收敛 + P2 包袱评估

**已落地**
7. **P0-2 影子 outcome 自动回填**：`shadow.reconcile(anchor_id, evidences, log=None)` 按当前证据状态回填待判定 supersede 记录——`superseded_by` 非空 → confirmed；`invalidated_at` 非空 → rejected；目标仍活跃或已不在库 → 保持 pending，不提前判 rejected。`add_evidence` 追加证据后 fail-open 调用 reconcile。测试 `test_intent_shadow_reconcile.py` 5 条；probe：被取代目标 → reconciled=1 / confirmed=1 / precision=1.0。
8. **P1-4 短语表收敛**：四处重复的承接/确认/追加/回指短语并入 `intent/phrases.py`（CONTINUE / SAME / CONFIRM / EXPAND / ANAPHOR / CONTINUE_OR_SAME）；`context.py`、`coupling_gate.py`、`intent_plan.py` 改为导入共享集合，本地别名保留既有测试引用。测试 `test_intent_phrases.py` 4 条。
9. **P1-4 normalize 接入骨架预处理**：`matcher.skeleton` 在取值槽抹除前先过 `normalize` 同义归一。gate 18 条标注 case 回归保持通过（42 passed / 4 xfailed，xfail 为已登记的字面判据固有漏判）。
10. **P1-4 ctx 口径（按现状收口，不增死参数）**：上下文承接已在规划层 `classify_turn` 完成——pending 开放任务 + 短语预判定先于 `userintent.classify`；分类器本体保持无状态，未追加只存不用的 context 形参。
11. **分析层异常守卫加宽**：`analysis.analyze` 判定器异常捕获由 `FileNotFoundError / ImportError` 扩到 `TypeError / ValueError`，降级 insufficient，不产出覆写帧；分支注释编号重复已修正。测试 `test_intent_analysis.py` 1 条。
12. **P2-7 包袱评估结论**：numpy 已隔离在 optional `experiments` extra，生产依赖（click / pyyaml）不含它；`head.py` docstring 标注为离线实验资产，生产运行时无 importer。删除 head.py 会破坏 `train_head.py`、`labelnoise.py` 与 `test_intent_conformal.py`，属不可逆删除，保留待显式授权后迁移再删。

### 第四轮：健壮性小项收口（E1/E3/E4 + C2 前提落记录 + D3 残留清理）

**已落地**
13. **E1 单字规范词/增量词边界匹配**：`perception._hits` 对 NORM/INCREMENT 的单字中文词按字边界匹配，「反应」里的「应」、「刚才」里的「才」不再误命中；指代词与疑问标记保持子串匹配（「那条」的「那」仍可解指）。测试 `test_intent_perception_boundary.py` 4 条。
14. **E3 追加判定句读归一**：`gate.is_append` 抹掉空白与句读标点后再做子句包含，标点/空格差异不再漏配追加关系。测试 `test_intent_gate_append.py` 2 条。
15. **C2 前提声明进决策记录**：新增 `conformal.decide_with_note(pred_set, max_ask)`，返回 `action + note(coverage_note)`；`decide` 纯字符串形状不变。可交换性前提不再只留在模块 docstring。测试 `test_intent_conformal_note.py` 2 条（纯 Python，不依赖 numpy）。
16. **D3 残留清理**：删除 `userintent._PROTO` 空缓存与无 importer 的废弃 `prototypes()` 桩；全仓 grep 无残留引用。`request_profile._hit` 标注子串匹配边界（漏标优于误标）。

**测试基线**：当前 **832 passed / 22 skipped / 4 xfailed**，无失败。

### 第五轮：实验头归档 + 校准样本采集链路

**已落地**
17. **D1 线性头迁出生产包**：`liquid_loop/intent/head.py` 归档到 `experiments/intent_engine/head.py`；两处冻结离线脚本导入路径同步更新。生产包 `liquid_loop.intent` 与运行时路径零 head 引用；numpy 仅保留在 optional `experiments` extra 供归档脚本使用，生产依赖（click / pyyaml）不含它。
18. **Conformal 测试脱钩 numpy/head**：`test_intent_conformal.py` 改为 stdlib 随机生成样本，移除线性头两条测试与 numpy `importorskip`；保形数学测试在无 numpy 环境下直接运行。
19. **P1-6 校准样本采集器**：新增 `intent/calibration.py`——`record(probs, label, pending)` 追加候选行，`load_samples()` 只返回已确认（label 非空、pending=False）的 `(probs, label)`；概率键归一为类别 value。侧车 `observe_turn` 把分布落盘为 pending 行，不参与派发决策。测试 `test_intent_calibration.py` 3 条。

**测试基线**：当前 **833 passed / 22 skipped / 4 xfailed**，无失败。

**未落地（数据边界，非代码缺口）**
- **校准样本标注与接入**：采集链路在位；pending 行需经真实标签确认后才进入 `conformal.calibrate`，本轮不手工编造 case。预测集合仍无运行时调用方，待确认样本积累后接入。
- **固有字面边界（保留登记，不本轮扩写）**：否定/纠正句法抽取、封闭取值槽词表、弱实体推断占比、认知层绑定权重写死——属零依赖字面判据的确定损失，方向为保守漏判。

### 第六轮：undo 恢复与影子闭环衔接 + 惰性资产清点

**已落地**
20. **undo 恢复后重跑 reconcile**：新增 `shadow.reconcile_state(state, log=None)`——按 `anchor_id` 分组证据，逐锚点回填待判定记录；接受 WorkspaceState、dict、同名属性对象三种形态。`storage.restore_undo` 覆盖恢复快照后 fail-open 调用，回填计数计入返回字典 `intent_reconcile`；任何异常都不阻断恢复。测试 `test_intent_shadow_reconcile.py` 2 条 + `test_undo_snapshot.py` 1 条。
21. **惰性资产清点（只登记，不删除）**：
    - `liquid_loop/` 下 9 个 `.bak_*` 源码备份（cli、cpe、guard、rar×5、workspace_models）；
    - `experiments/` 离线研究资产（脚本、审计台账、live 样本、shadow 日报）；pytest `testpaths=["tests"]`，不被测试收集；生产代码无 import 引用，仅注释提及；
    - 2 个 skip 测试文件（`test_intent_ood_failure_modes.py`、`test_intent_shadow.py`），skip 原因为向量判据已下线；
    - `liquid_loop/_archive/` 历史 changelog 与旧召回脚本。
    去留待显式授权；本轮保持原状，未做删除或迁移。

**测试基线**：当前 **836 passed / 22 skipped / 4 xfailed**，无失败。

**未落地（边界保留）**
- **校准标签接入**：pending 行待真实标注确认后进入 `conformal.calibrate`；本轮不编造 case。
- **核心模块测试补盲**：storage、session、guard、workspace_ops 等先逐个复核 tests 子目录覆盖情况，再按风险补 case；本轮未新增。
- **大模块拆分**：cli.py（1593 行）、session.py（876 行），待改动频繁、触发回归时再拆，当前不提前重构。
