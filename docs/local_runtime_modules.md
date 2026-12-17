# 本地运行时模块与机制地图

更新时间：2026-12-17。代码基线：`liquidloop-core/liquid_loop/`；全量回归 837 passed / 22 skipped / 4 xfailed / 0 failed。

本文只记录液环本地、确定性运行时内的模块、公共符号、调用方式和边界。外部模型权重、LoRA 蒸馏、Agent 训练、基准 runner、真实浏览器驱动和设备 ADB 能力不在本地运行时范围内。

## 1. 分层地图

```
事件/事实记录层
  └─ StructuredMemory：事件、facts、interactions、anchors 与周期整合

上下文压缩与失败审计层
  ├─ ExtractiveCondenser / compress_context：阈值触发的提取式压缩，不生成摘要
  └─ local_failure_pair_audit：完整成功轨迹 vs 压缩失败轨迹，定位首个分叉和缺失状态片段

工具注册表与程序性记忆层
  ├─ ToolRegistry / ToolDef：工具元数据、参数校验和动作面注册
  ├─ ProceduralRegistry：SOP 程序性记忆准入、分阶段部署与任务召回
  └─ LocalControlledToolDispatcher：9 个受控工具，按工作区边界和审批策略调度

入口层
  └─ liquid_loop/cli.py：Click CLI；本地失败配对审计命令在此暴露
```

## 2. 命名与来源区分规约

| 中文正式名 | 中文昵称 | 本地模块 ID | 本地机制 ID | 本地文件 | Canonical 本地公共符号 | 外部来源标签 | 来源溯源位置 | 禁止混用称谓 |
|---|---|---|---|---|---|---|---|---|
| 液环轨迹失败配对审计 | 配对审计 | `ll-local-failure-pair-audit` | `trajectory-failure-pair-audit` | `liquid_loop/failure_pair_audit.py` | `local_failure_pair_audit` | ACON（arXiv:2510.00615；GitHub `microsoft/acon`；MIT） | 模块常量 `UPSTREAM_SOURCE`；军师报告与注册表 provenance | 不得把本地模块称为 ACON 压缩器、ACON LoRA、ACON benchmark runner 或 ACON 训练栈 |
| 液环本地受控工具调度器 | 受控调度器 | `ll-local-controlled-tool-dispatcher` | `controlled-tool-dispatcher` | `liquid_loop/local_controlled_tool_dispatcher.py` | `LocalControlledToolDispatcher`, `build_local_controlled_tool_registry`, `LOCAL_CONTROLLED_TOOL_MAP` | GenericAgent（仅原子工具语义参考；未 vendoring 原始运行时） | 模块常量 `UPSTREAM_SOURCE`；工具 metadata 的 `source_label` / `source_tool` | 不得把调度器称为原始 GenericAgent 前端、ADB 设备控制、运行时装包、动态工具自写入或持久浏览器登录态实现 |

规则：

1. 本地代码符号、模块文件名和机制名使用 `local` / `Local` / `ll-local-` 口径；中文正式名与昵称只作为展示称谓，外部专有名词只进入 `UPSTREAM_SOURCE`、metadata 的 `source_label` / `source_tool` 和文档“来源”列。
2. 旧公开别名（`audit_failure_pair`、`LocalGenericToolAdapter`、`GenericAgentAdapter`、`LOCAL_GENERIC_TOOL_MAP`、`GENERIC_AGENT_TOOL_MAP`、`build_local_generic_tool_registry`、`build_generic_agent_registry`）仅为向后兼容保留；新代码和文档使用 canonical 本地符号。
3. 工具名 `ltd_*` 是现有受控工具运行名；其上游来源由 metadata `source_tool` 追溯，不代表本地模块继承完整原始系统。

## 3. 模块清单

| 文件 | 公共符号 | 职责 | 调用方式 | 边界 |
|---|---|---|---|---|
| `failure_pair_audit.py` | `local_failure_pair_audit(success_events, failure_events)` | 按事件 ID 对齐成功/失败轨迹，返回首个分叉事件、缺失证据、类别计数和保留建议 | Python 函数；也由 CLI `junshi-failure-audit` 调用 | 只读、零 LLM；不改写记忆，不推断任务成功率 |
| `local_controlled_tool_dispatcher.py` | `LocalControlledToolDispatcher`, `build_local_controlled_tool_registry`, `LOCAL_CONTROLLED_TOOL_MAP` | 把外部 GenericAgent 思路的原子工具语义接入液环 `ToolRegistry`，按工作区边界调度 | `dispatcher.call(tool_name, args)`；无独立 CLI | 不包含原始 GenericAgent 前端、ADB、运行时装包、动态工具自写入或持久浏览器登录态 |
| `context_compress.py` | `ExtractiveCondenser`, `compress_context`, `estimate_tokens`, `structured_note` | 超阈值提取式保留上下文行；把结论、证据、待开放项分桶 | Python 函数/类 | 提取式压缩，不生成新摘要；异常 fail-open |
| `structured_memory.py` | `StructuredMemory`, `add_event`, `consolidate_events`, `recall_events` | 事件级 facts/interactions/anchors 记录，周期整合和召回 | Python 类或便捷函数 | 本地事件记忆；不替代 8790 共识记忆层 |
| `procedural_memory.py` | `ProceduralRegistry`, `ProceduralMemory`, `procmem_admit`, `procmem_recall` | SOP 程序性记忆准入、shadow/canary/active 阶段部署和任务路由召回 | Python 类或便捷函数 | sidecar 持久化；fail-open，持久化失败会在结果中提示 |
| `tool_self_report.py` | `ToolDef`, `ToolRegistry`, `normalize_args`, `get_registry` | 工具定义、注册表、参数规范化和参数校验 | Python 类/函数 | 只管理工具自述与调度元数据，不执行未授权命令 |
| `cli.py` | Click `main`；`junshi-failure-audit` | 命令行入口；暴露本地失败配对审计 CLI | `liquid-loop ...` 或 `python -m liquid_loop.cli ...` | 液环本地受控工具调度器没有独立 CLI |

## 4. 本地轨迹失败配对审计使用说明

### 3.1 Python 调用

```python
from liquid_loop import local_failure_pair_audit

success_events = [
    {"id": "e1", "action": "read budget", "facts": ["预算 30 万"], "state": "status=ready", "observation": ""},
]
failure_events = [
    {"id": "e1", "action": "read budget", "facts": ["project overview"], "state": "", "observation": ""},
]

result = local_failure_pair_audit(success_events, failure_events)
```

返回字段：

| 字段 | 含义 |
|---|---|
| `ok` | 是否完成有效对齐审计 |
| `aligned` | 两侧事件 ID 是否按序对齐 |
| `reason` | 无效原因；有效审计为空字符串 |
| `event_count` | 成功轨迹事件数 |
| `divergence` | 首个分叉事件：`index`、`event_id`、`reason`；无分叉为 `None` |
| `evidence` | 成功轨迹存在、失败轨迹缺失的片段，含事件 ID、字段、类别、片段文本 |
| `missing_fields` | 缺失片段类别计数 |
| `retained_suggestions` | 去重后的建议保留片段 |

无效输入：缺成功轨迹、缺失败轨迹、事件不是字典、两侧事件 ID 不一致。

### 3.2 CLI 调用

```bash
PYTHONPATH=. uv run python -m liquid_loop.cli junshi-failure-audit \
  --success '[{"id":"e1","action":"read budget","facts":["预算 30 万"],"state":"status=ready","observation":""}]' \
  --failure '[{"id":"e1","action":"read budget","facts":["overview"],"state":"","observation":""}]'
```

### 3.3 已验证行为

- 直接函数调用返回 `ok=true`，能定位首个分叉事件和缺失证据。
- CLI 子进程退出码 0，JSON 输出包含缺失片段。
- 定向测试：`tests/test_failure_pair_audit.py`，7 项通过。

## 5. 液环本地受控工具调度器使用说明

### 5.1 构造调度器

```python
from pathlib import Path
from liquid_loop import LocalControlledToolDispatcher, ProceduralRegistry

workspace = Path("./local-tool-workspace")
procedural = ProceduralRegistry(workspace)

dispatcher = LocalControlledToolDispatcher(
    workspace_root=workspace,
    procedural_registry=procedural,
    browser_driver=None,      # 受控浏览器驱动；未注入时 web 工具返回 blocked
    approval_callback=None,   # 审批回调；未注入时 ask_user 返回 blocked
)
```

统一调用形态：

```python
result = dispatcher.call("ltd_file_read", {"path": "notes/a.txt"})
# result = {"ok": True, "tool": "...", "result": ..., "error": None}
# 失败时 result["ok"] is False，result["error"] 记录拦截原因
```

### 4.2 已注册工具

| 工具 | 域 | 风险 | 需审批 | 本地行为 |
|---|---|---|---|---|
| `ltd_code_run` | terminal | high | 是 | 默认禁用；只返回禁用诊断，不执行代码 |
| `ltd_file_read` | filesystem | low | 否 | 读取工作区根目录内文本文件 |
| `ltd_file_write` | filesystem | medium | 是 | 在工作区内创建或覆盖文本文件 |
| `ltd_file_patch` | filesystem | medium | 是 | 对工作区内文件做一次字符串替换 |
| `ltd_web_scan` | browser | medium | 否 | 仅调用注入的浏览器驱动；未注入则 blocked |
| `ltd_web_execute_js` | browser | medium | 是 | 仅调用注入的浏览器驱动；未注入则 blocked |
| `ltd_ask_user` | human_approval | medium | 是 | 仅调用注入的审批回调；未注入则 blocked |
| `ltd_update_working_checkpoint` | memory | low | 否 | 保存短期工作 checkpoint |
| `ltd_start_long_term_update` | memory | low | 否 | 把 SOP 准入 `ProceduralRegistry`；注册表未注入则 blocked |

### 4.3 文件链路示例

```python
write = dispatcher.call("ltd_file_write", {"path": "notes/a.txt", "content": "old body\nsecond line"})
read = dispatcher.call("ltd_file_read", {"path": "notes/a.txt"})
patch = dispatcher.call(
    "ltd_file_patch",
    {"path": "notes/a.txt", "old_text": "old body", "new_text": "new body"},
)
```

路径穿越（例如 `../outside.txt`）、未知工具、参数类型错误都会返回 `ok=false`。

### 4.4 注入依赖协议

浏览器驱动需实现：

```python
class BrowserDriver:
    def scan(self, url: str) -> dict: ...
    def execute_js(self, url: str, expression: str) -> dict: ...
```

审批回调签名：

```python
def approval_callback(question: str, context: dict) -> dict:
    return {"approved": True, "question": question, "context": context}
```

调度器不自行打开浏览器、不发起真实网络请求；真实驱动必须由上层显式注入。

### 4.5 已验证行为

- 注册表生成 9 个受控工具，名称、风险、审批元数据齐全。
- 文件 write → read → patch 链路在隔离工作区内真实落盘，磁盘内容随 patch 更新。
- 路径穿越、默认禁用的 code_run、未知工具、错误参数类型被拦截。
- 注入浏览器驱动、审批回调和程序性注册表后，对应调度链路成功；SOP 契约写入 `ProceduralRegistry`。
- 定向测试：`tests/test_local_controlled_tool_dispatcher.py`，14 项通过。

## 5. 相邻本地机制

### 5.1 上下文压缩

```python
from liquid_loop import compress_context, structured_note

compressed, report = compress_context(texts, threshold=2000)
note = structured_note(texts, threshold=2000)
```

`compress_context` 返回 `(压缩后文本列表, CondenseReport)`；`structured_note` 返回 `answer`、`evidence`、`open` 三个提取式分桶列表。

### 5.2 结构化事件记忆

```python
from liquid_loop.structured_memory import StructuredMemory

memory = StructuredMemory("./.liquid/structured-memory.json")
memory.add_event({"facts": ["预算 30 万"], "interactions": [], "anchors": ["budget"]})
summary = memory.consolidate(force=True)
hits = memory.recall("预算", top_k=5)
```

### 5.3 程序性 SOP 记忆

```python
from liquid_loop import ProceduralRegistry

registry = ProceduralRegistry("./.liquid")
admit = registry.admit(
    skill_id="safe-file-patch",
    task_tags=["filesystem", "patch"],
    invocation="read target file, verify old_text, then apply one patch",
    evidence="read returned content; patch applied once",
    contract={"outputs": ["content", "patch"]},
)
sops = registry.recall_for_task("patch a workspace text file", top_k=3)
```

## 6. 验证口径

- 本地失败配对审计定向测试：7 passed。
- 液环本地受控工具调度器定向测试：14 passed。
- 全量回归：837 passed / 22 skipped / 4 xfailed / 0 failed（2026-12-17）。
- 本次运行时 smoke 已验证：本地审计直接函数 + CLI；本地调度器文件链路、边界拦截、注入依赖调度和 SOP 落库。
- 调度器成功只代表本地受控工具可用，不代表原始 GenericAgent 的完整前端、设备控制或浏览器自动化能力可用。
- 编排层守卫、拒绝规则与审批台账（`progress_guard.py` / `refuse_rules.py` / `approval_ledger.py`）的接线现状见 [intent_orchestration_map.md](intent_orchestration_map.md) L2 层，不在本文本地运行时清单内。
