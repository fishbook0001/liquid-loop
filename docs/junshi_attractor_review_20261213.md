# 军师调研吸引子复核：2026-12-13 晨间简报

- 复核时间：2026-12-13（Asia/Shanghai）
- 复核对象：本轮定时简报中的模型动态、Agent 框架、记忆/编排论文与社媒转述
- 台账：`attempts.py` 对 8 个候选对象查询均无历史命中；本文件只做调研评估，不登记 8790、不投喂
- 本地基线：L1 意图侧车 → `TaskContract` → L2 编排执行 → L3 记忆原语；详见 `docs/intent_orchestration_map.md`

## 1. 吸引子口径（从本地代码与地图取证）

| 编号 | 吸引子 | 本地落点 | 命中标准 |
|---|---|---|---|
| A | 有界意图契约 | `contract.py`：goal / inputs / boundaries / acceptance / stop / metadata；`validate_contract` | 机制服务于“契约外不可读、不可写、不可对外” |
| B | 分阶段编排与刹车 | `orchestrator.py` 入队 / 预检 / 派发 / 验收；`safety.py` 确认与刹车；`acceptance.py` 验收闸门 | 阶段闸门、人工确认、隔离会话、失败回退到重规划 |
| C | 记忆治理与检索裁定 | `state_adjudicator.adjudicate`、`premise_guard.filter_premises`、`invalidation_fanout`、`memory_action.py`、`load_controller` | 记忆适用度/效用裁定、前提过滤、视图选择、失效扩展、冗余控制 |
| D | 本地轻量与离线边界 | bge-small-zh CPU 嵌入；可选依赖；本机 M4 / 16GB，不做训练 | 不引入必须本地大模型推理、训练管线、重型数据库或图检索引擎 |
| E | Skill / 台账安全 | junshi registry、wire/ab/recall/closure 闸门；本地静态审计报告 | 注册表元数据、保存前风险扫描、敏感操作确认、供应链边界 |

## 2. 分级规则

- **S 强相关**：机制可直接映射到 A–E 现有原语，且本次有官方文档或 arXiv 一手摘要支撑；进入深调。
- **M 中相关**：方向相邻，但受本地边界（训练、IM 平台、本地大模型、重型存储）限制；只萃取可借用的检查点，不立项。
- **W 弱相关 / 排除**：厂商产品口径、单一来源传闻、IM 机器人平台、社媒评价；不进入机制萃取。

## 3. 总览评估

| 简报项 | 级别 | 命中吸引子 | 裁决 | 依据摘要 |
|---|---|---|---|---|
| Gemini Chrome Skills：参考文件、对话生成、自动匹配、保存前扫描 | **S** | E、A | 借注册表与安全治理机制，不引 Chrome/Gemini 平台 | 官方博客：技能挂参考文件；开放 SKILL.md；自动调用先读名称/描述；保存前 VirusTotal 扫提示注入与恶意链接；脚本文件不可上传；敏感动作仍需确认 |
| Mastra Factory：issue→分诊→规划→实现→评审的 Agent 看板 | **S** | B、C | 借阶段闸门、会话隔离、观察记忆压缩；不引 Slack、TypeScript 框架与云沙箱 | 官方文档：每工作项独立会话；仓库克隆进隔离沙箱；阶段可配人工介入；durable agent + 会话记忆；观察记忆压缩为笔记；信号可在运行中纠偏 |
| Hindsight：Agent 长期记忆 MCP 服务 | **S** | C、D | 借多信号检索、记忆库隔离与敏感信息脱敏思路；不引其图存储 / cross-encoder / LLM 依赖栈 | 官方与第三方档案：retain / recall / reflect；抽取事实、实体、关系、时间；语义 + BM25 + 图 + 时序四路检索；记忆库隔离；保留/反思需 LLM provider；安装与权限边界需另验 |
| B-MEM：信念状态约束过程知识使用 | **S** | C、A | 借“先判适用度与效用，再把可用内容转成执行指引”；RL 训练版本不落地 | arXiv 2612.16400：显式信念状态来自历史动作与观察；评估每条检索技能的适用性与效用；避免传统 RAG 直接注入不必要或不可行步骤；推理框架即可运行，另有 RL 训练用法 |
| MemRx：记忆视图转换路由 | **S** | C | 借“按查询选择原始/转换视图 + 检索探针信号”；监督信号落地前需 held-out 样本 | arXiv 2612.10320：固定转换对不同查询互有损益；PCR 结合查询表示与轻量检索探针提取的记忆状态信号估计视图效用；DUS 融合证据充分性、答案正确性与 gold F1；推理时只调用所选视图、单次 LLM 调用 |
| ProSPECT：进度状态一致性与错误传播控制 | **S** | B、C | 借外部进度状态、动作前后一致性校验与局部反馈；不设独立恢复 Agent、不做全轨迹重规划 | arXiv 2612.12854：独立于执行体的外部进度状态；动作前 prospective、动作后 retrospective 校验；规则风险筛查 + 结构化验证器；定位局部不一致并反馈纠正；配套首错定位诊断基准 |
| ForeAct：动作粒度未来动作预测 | M | B、D | 仅借“未来动作草图一致性”作为离线影子特征；不接训练头、不做微调 | arXiv 2612.12987：两个轻量训练头预测未来动作分布并保持预测一致；部署时移除头，保持单次 ReAct；本机不做训练，训练目标与头结构不引入 |
| DeepSeek Harness 0.3.0-alpha.1：IM 插件 + 代码评审工作区 | M | B、E | 代码评审闸门可观察；IM 插件与远程控制方向排除；alpha 预览不立项 | 简报转述；本地已拒绝 IM 机器人平台；远程连接与插件权限需单独安全评估，不能随框架引入 |
| PraisonAI：离线 Python Agent 框架 | M | D、B | 离线原则可对照；运行依赖 Ollama/vLLM，本机当前无对应本地模型服务；不引入框架 | 官方/PyPI：离线需本地模型经 Ollama 或 vLLM；核心 SDK、YAML、MCP、Dashboard 为上层产品形态；与现有契约编排层重叠，无必要替换 |
| GPT-6.3 Astra：原生音视频 + 长时任务 | W | B（弱） | 只跟踪厂商口径；无本地可萃取机制 | 简报基准与成本来自媒体转述，未见官方原文；长任务编排方向已由本地 B 层覆盖 |
| Claude Duet：团队办公 Agent 预览 | W | — | 产品订阅与权限口径，不调研 | 第三方报道，官方 changelog 未核到 |
| Anthropic 风险评级上调、下一代训练延期 | W | E（弱） | 递归自研风险治理作为背景；不形成工程需求 | 高层安全政策口径，无可复用本地模块 |
| Accio Work：集成 DeepSeek V4 / Qwen 3.6 | W | — | 单一快讯，待官方来源复核 | 无产品页或发布说明；不纳入候选 |
| 微博社媒转述（GPT-6.3、数学难题、个人实测观感） | W | — | 不萃取 | 个人评价与未验证结果，不构成机制证据 |

## 4. S 级深调：机制 → 本地落点 → 裁决

### 4.1 Gemini Chrome Skills（E / A）

**一手证据**：Google The Keyword，2026-12-10，`https://blog.google/products-and-platforms/products/chrome/gemini-chrome-skills-update/`。

**可萃取机制**

1. 技能 = 指令 + 参考文件；参考文件只在指令需要时读取，不把长上下文塞进提示词。
2. 自动匹配先暴露短名称与描述；命中后才读完整指令与附件。
3. 保存前做风险扫描：提示注入、恶意域名、钓鱼链接；可执行脚本文件不可上传。
4. 每个技能的自动调用可单独开关；发邮件、加日历等敏感动作仍需用户确认。

**本地映射**

- E：junshi registry 的候选元数据应保持触发词、适用域、边界可被短描述检索；完整规则书不应在候选未命中时加载。
- A：参考资料进入 `TaskContract.inputs` 后才对执行代理可见；技能/报告附件不能绕过 `boundaries`。
- 安全：本地 Skill 与脚本资产继续按不可信外部数据处理；保存/登记前的提示注入与链接扫描仍是审计残余项（见 `docs/security_audit_local_20261213.md` §5）。

**裁决**：借注册表分层加载与保存前风险闸门；不引入浏览器扩展、云端技能市场或 Gemini 运行时。

### 4.2 Mastra Factory（B / C）

**一手证据**：`https://factory.mastra.ai/what-is-factory`；HN 发布帖与 Mastra 博客补充 durable agent、观察记忆、wiki 引用、信号纠偏。

**可萃取机制**

1. 工作流阶段：Intake → Triage → Planning → Build → Review → Done；每阶段可配自动或人工。
2. 每个工作项独立会话与沙箱；Factory 项目位于被改仓库之外，不改本地 checkout。
3. 观察记忆把长对话压缩成笔记；会话保留状态而不携带全部消息。
4. 运行中可通过信号追加上下文或纠正范围，worker 在当前执行内吸收更新。

**本地映射**

- B：`OrchestratorCore` 的入队、预检、派发、验收对应阶段闸门；`SafetyBrake` 负责不可逆/对外动作确认；契约无效或验收不通过回到重规划，而不是执行代理自行扩权。
- C：观察记忆压缩可对照现有记忆 consolidate 路径；只保留结论、决策与失效证据，不把全量对话历史作为前提。
- 边界：不引入 Slack 入口、TypeScript Agent 框架、云沙箱；仓库隔离思路可用于本地工作目录约定，不代表需要新平台。

**裁决**：借“阶段闸门 + 独立会话 + 状态压缩 + 运行纠偏信号”；平台组件不落地。

### 4.3 Hindsight（C / D）

**一手证据**：`https://hindsight.vectorize.io/blog/2026/03/04/mcp-agent-memory`；仓库更名与检索结构见 `https://hindsight.ai/blog/vectorize-is-now-hindsight-ai` 与 FollowAgents 档案。

**可萃取机制**

1. 三操作：retain 存储、recall 检索、reflect 推理；记忆抽取事实、实体、关系、时间戳。
2. 检索不只靠向量：语义、BM25 关键词、图关系、时序四路并行，再由 rerank 收敛。
3. Memory Bank 隔离：用户 / Agent / 项目分库，禁止跨库泄漏；保留阶段可做密钥与 PII 模式脱敏或阻断。
4. 已知限制：retain / reflect 需要配置 LLM provider；嵌入式安装存在平台 caveat；认证、授权、备份、多租户边界文档不足，生产采用前必须实测。

**本地映射**

- C：现有链路以原型相似度 + 语义匹配为主；`premise_guard` 过滤未决/失效前提，`state_adjudicator` 裁定 KEEP / STALE / REPLACE / UNKNOWN。可借鉴的是“检索信号多样性”和“库隔离 + 敏感信息预处理”，不是照搬图存储或 cross-encoder。
- D：Hindsight 后端为 PostgreSQL + pgvector，含知识图谱遍历与 cross-encoder rerank；本地已拒绝 Postgres/pgvector 与图检索库，MCP 服务、Docker 全栈与 LLM 依赖不进入当前实现。

**裁决**：登记为记忆治理参考资产；先复核本地记忆隔离与脱敏现状，再决定是否补关键词/时序辅助信号；不安装其服务栈。

### 4.4 B-MEM（C / A）

**一手证据**：arXiv:2612.16400，`https://arxiv.org/abs/2612.16400`。

**可萃取机制**

1. 显式信念状态：由历史动作与观察推断环境状态与任务进度，作为检索知识的接地条件。
2. 技能适用性与效用评估：不是检索到就注入上下文；先判断该过程知识是否适用于当前状态、是否有用，再抽取可执行内容。
3. 不可行步骤阻断：传统 RAG 直接塞技能会引导 Agent 跟随不必要或不可行流程；B-MEM 用信念状态约束知识使用。

**本地映射**

- C：对应 `premise_guard` 的前提有效性过滤与 `state_adjudicator` 的记忆状态裁定；候选记忆/规则在进入执行指引前先过适用度与效用判断。
- A：评估结论应进入 `TaskContract.metadata` 或候选出价，执行代理只接收通过过滤的输入。
- 边界：论文另有 RL 训练用法；本机不做训练，训练目标、奖励与策略更新不落地。

**裁决**：推理期“信念状态 → 适用度/效用 → 指引裁剪”可作为候选设计；训练版本排除。

### 4.5 MemRx（C）

**一手证据**：arXiv:2612.10320，`https://arxiv.org/abs/2612.10320`。

**可萃取机制**

1. 同一记忆的原始视图与转换视图各有损益；不存在固定转换对所有查询占优。
2. PCR：查询表示 + 轻量检索探针提取的记忆状态信号，估计各视图效用。
3. DUS：证据充分性判断、答案正确性判断与 gold-answer F1 融合；F1 区分度弱时提高判断信号权重。
4. 推理时只在选中视图上执行，单次 LLM 调用。

**本地映射**

- C：可对照 `load_controller.route` 的候选冗余控制与召回排序；未来若存在原始记忆、压缩记忆、规则摘要等多视图，可按查询选择视图，而不是全部拼接。
- 阻塞：DUS 需要 held-out 证据充分性标注与答案正确性评估；当前少数类样本不足、外部样例未补齐，路由监督信号不能凭空生成。

**裁决**：视图路由结构登记为参考；实现前置是补齐评测样本与负向查询；不先上多视图拼接。

### 4.6 ProSPECT（B / C）

**一手证据**：arXiv:2612.12854，`https://arxiv.org/abs/2612.12854`。

**可萃取机制**

1. 外部进度状态独立于执行体，避免执行体自述进度替代客观状态。
2. 动作前 prospective 校验、动作后 retrospective 校验；检查动作语义与外部任务状态是否一致。
3. 规则风险筛查 + 结构化验证器；输出局部不一致反馈，引导后续行为纠正。
4. 不依赖独立恢复 Agent，也不触发全轨迹重规划；配套诊断基准用于进度评估与首错定位。

**本地映射**

- B：对应 `OrchestratorCore.complete` 验收与 `SafetyBrake` 刹车；进度状态应来自契约验收规则与外部结果，而不是执行代理自述“已完成”。
- C：局部反馈可接入记忆失效扩展；发现前提或状态被动作推翻时，走 `invalidation_fanout` 扩展候选，不自动删除记忆。
- 边界：不新增独立恢复 Agent；全量重规划只在契约失败、验收不通过或需要确认时由编排层触发。

**裁决**：阶段一致性校验已落地为本地规则子集，见 §7；LLM 验证器、独立恢复 Agent 与全轨迹重规划仍不引入。

## 5. M 级观察项的本地边界

| 项 | 可借鉴点 | 不落地原因 |
|---|---|---|
| ForeAct | 未来动作草图、连续预测一致性；部署时移除辅助头 | 核心收益来自微调训练；本机不做训练，头结构不引入；一致性思想可留作离线影子指标 |
| DeepSeek Harness | 代码评审工作区、会话内任务上下文 | IM 插件与远程控制属已排除方向；alpha 预览；安全边界未审 |
| PraisonAI | 离线运行、本地数据不出机的产品约束 | 依赖 Ollama/vLLM 本地模型；与现有 Python 契约编排层功能重叠，无需替换 |

## 6. 本轮处置口径

- 未向 8790 投喂任何候选；未写 registry；未做外部 commit/push。
- S 级结论默认只是机制参考；落地必须满足“本地可导入模块 + 模块外调用点 + 可执行测试”的「落」定义。
- 下一步优先级：B-MEM 适用度/效用过滤对照现有 premise guard → MemRx 多视图路由样本前提 → Mastra 阶段闸门会话隔离约定 → Hindsight 检索信号与隔离复核。

## 7. 源码可得性与轻量化落地记录（2026-12-13 下午）

### 7.1 已落地：ProSPECT 规则子集

| 项 | 取证 / 结果 |
|---|---|
| 源码状态 | arXiv:2612.12854 HTML/摘要未给出明确 GitHub 仓库；本次不臆造仓库地址，落地内容是论文规则机制的本地确定性重写，不是源码搬运 |
| 本地模块 | `liquid_loop_orchestrator/progress_guard.py` |
| 调用点 | `OrchestratorCore.guard_action`（动作前）；`OrchestratorCore.complete`（动作后结果核对） |
| 测试 | `tests/test_progress_guard.py`，8 条行为测试 |
| 保留规则 | 输入实体接地、重复动作识别、契约外更新拦截、既有事实冲突识别 |
| 排除部分 | 结构化 LLM 验证器、独立恢复 Agent、全轨迹重规划、诊断基准数据集 |
| 依赖边界 | 标准库 `dataclasses` / `typing`；未新增 PyPI 依赖，未引入数据库、向量库、训练流程 |

### 7.2 其他候选源码与排除原因

| 候选 | 源码 / 栈取证 | 本地裁决 |
|---|---|---|
| B-MEM | 官方代码 `https://github.com/kms0805/B-Mem`；临时浅克隆到 `/tmp/B-Mem`。依赖含 torch、transformers、vLLM、ray、pymilvus；技能适配由同一模型调用完成，ALFWorld/WebShop 环境与 RL/SFT 路径耦合 | 仅保留“信念状态 → 适用度/效用 → 指引裁剪”的设计参照；不移植训练、嵌入服务、Milvus 或模型适配调用 |
| MemRx | arXiv:2612.10320 HTML 未核到官方仓库；路由器为离线监督训练产物，DUS 需要证据充分性、答案正确性与 gold F1 标注 | 当前 held-out 样本不足；不生成监督信号，不落地视图路由 |
| Hindsight | 服务后端为 PostgreSQL + pgvector、实体关系图、cross-encoder rerank，并配置 LLM provider；MCP 服务形态与本地拒绝的重型数据库/图检索栈冲突 | 仅借鉴多信号检索、记忆库隔离、敏感信息预处理思路；不安装服务栈 |
| Mastra Factory | 公开模板仓库为 `https://github.com/mastra-ai/template-factory`；运行形态为 TypeScript Agent、Slack 线程、云沙箱、GitHub/Linear 集成 | 阶段闸门与独立会话思路已对照现有编排层；不引入 TS 框架、Slack、云沙箱或外部工单平台 |
| Gemini Chrome Skills | 闭源平台功能，无可拉源码 | 只借鉴短描述匹配、参考文件按需加载、保存前风险扫描与敏感动作确认 |

### 7.3 验证记录

- 新增守卫测试：8 passed。
- 相关编排 / 记忆闸门测试：37 passed。
- 全量 core 回归：678 passed，3 xfailed，0 failed。
- junshi registry gate：6 passed。
