# 本地静态安全审计报告（2026-12-13）

## 1. 范围与方法

- 环境：Mac mini，Apple M4 / 16GB / arm64，macOS。
- 扫描方式：纯静态规则扫描（shell 调用、命令拼接、出站网络、文件写、持久化、密钥字面量、Skill 提示词信号、MCP 配置）；未启动任何扫描服务，未安装第三方包。
- 自有代码范围（排除 `_vendor`、`reports/vera` 归档与历史 `_archive`）：
  - `liquidloop-core/liquid_loop/`：92 个 Python 文件。
  - `junshi/orchestrator/` 活动脚本 36 个 + 根目录 3 个 + `miaoshou/skills/junshi-research/scripts/` 6 个。
- 本报告结论均可回溯到下列文件与行号；未取证项列入第 6 节残余项，不做定级。

## 2. 总体结论

本地存在审计面，但面窄、风险以代码卫生问题为主：

- 自有 Python 代码：**0 处硬编码密钥/令牌字面量**；网络出站均指向 GitHub API、抖音页面或本地回环记忆后端；未发现自启动/持久化写入。
- 真实需要处理的项：① MCP 配置明文令牌 + 两个配置文件权限过宽；② 一处 URL 未转义直接拼进 shell；③ 若干 `os.system`/shell 字符串建议改为 argv 列表。
- A.I.G 中基础设施 CVE 扫描、模型越狱评测、Agent 平台工作流扫描在本地无对应目标（见第 5 节）。

## 3. 发现明细

### A. Shell 调用与命令拼接

| # | 位置 | 事实 | 定级 | 说明 |
|---|------|------|------|------|
| A1 | `liquid_loop/freehand_local.py:182-211` | bash 工具：命令来自模型工具调用参数，`["bash","-lc",cmd]`，无命令白名单；有超时上限、工作目录限定、输出截断 | 中低（设计能力） | Agent 自带 shell 能力，风险随模型输出而定；本地单用户场景。加固方向：命令白名单或工作目录沙箱 |
| A2 | `junshi/orchestrator/quick_scan.py:88-93` | `fetch_text(url)` 将 URL 以双引号插值进 shell 串调 `fetch_douyin.py`，无 URL 格式校验与转义 | 中 | 链接来自用户粘贴/台账记录；含 `"`、`$()` 等元字符的构造链接理论上可跳出引号。建议改为 argv 列表调用 |
| A3 | `junshi/orchestrator/junshi.py:104,128,142` | `args.trajectory_cmd`、`args.cmd`、`args.scroll_cmd` 透传拼接进 shell 命令 | 低 | 本地 CLI 参数透传；建议 argv 化消除 shell 解析层 |
| A4 | `junshi/orchestrator/fetch_douyin.py:121-124` | `task`、`request_id` 插值进命令；页面 JS 通过 `input=js` 走 stdin，不进入 shell | 低 | task/request_id 由内部生成；维持现状可接受 |
| A5 | `junshi/miaoshou/skills/junshi-research/scripts/executor.py:337-346` | `os.system(f"python3 {SYNC_IDX} ... --dir {dirp}")`，`dirp` 来自 CLI `--dir` | 低 | 本地路径参数；建议改为 argv 列表 |
| A6 | `liquid_loop/crypto.py:45,54,66,98,113` | 全部 argv 列表调用固定二进制（`security`、`age`），无 `shell=True`，无字符串拼接 | 安全 | 口令经环境变量传给 age，代码侧无 shell 注入面 |
| A7 | `independent_verify.py:87`、`closure_pipeline.py:133`、`new_report.py:155`、`landing_gate.py:50` | subprocess argv 列表形式，固定脚本路径 | 安全 | — |

### B. 出站网络

- 出站目标实测：GitHub Search API（`quick_scan.py:158-164`）、抖音页面（`fetch_douyin.py:329-337`）、本地回环 `127.0.0.1:8790` 记忆后端（`ab_junshi_1207_channel.py:26`、`ab_junshi_1207_pmm.py:34`、`feed_junshi.py:105,123`）、OpenAI 兼容端点（`freehand_local.py:315-328`）。
- 未发现 `verify=False`、HTTPS 校验关闭；业务后端地址走环境变量 `LL_HOST` / `LL_BASE`，默认回环。
- OpenAI 兼容客户端的 API Key 取自 `OPENAI_API_KEY` 环境变量或构造参数（`freehand_local.py:318`），代码内无字面量。

### C. 密钥与凭证存放

- 自有 Python 代码：密钥/令牌/密码字面量赋值 **0 命中**。
- MCP 配置（`~/.claude/mcp-configs/mcp-servers.json`、`~/.workbuddy/.mcp.json`、`~/.meituan-catpaw/cua-repl/mcp-servers.json`）：以下服务凭证以**明文**写入 JSON 环境变量：
  jira（`JIRA_API_TOKEN`）、github（`GITHUB_PERSONAL_ACCESS_TOKEN`）、firecrawl、exa-web-search、fal-ai、browserbase、confluence（`CONFLUENCE_API_TOKEN`）、evalview（`OPENAI_API_KEY`）。
- 文件权限实测（2026-12-13 已收紧，三个文件均为 `600`）：
  - `mcp-servers.json`（claude）：原 `644` → 已改 `600`。
  - `.mcp.json`（workbuddy）：原 `644` → 已改 `600`（该文件 env 为空，仅配置暴露面）。
  - `cua-repl/mcp-servers.json`：`600`，合规未动。

### D. 文件写入与持久化

- 自有代码写入均落在项目 root、状态目录、台账、日志路径；未发现向 `~/Documents`、系统目录的写入。
- 未发现 LaunchAgent、cron、plist、`defaults write` 等自启动持久化写入。
- `closure_pipeline.py:193-203` 清理 `/tmp` 下固定前缀文件（`douyin_*.png`、`douyin_*.js`、`lc_*.json`、`diag*.json`），异常被吞掉；低风险。

### E. Skill markdown 提示词信号

- 活动用户 Skill 与 `~/.agents/skills/tabbit` 中，未检出指令劫持（ignore previous / disregard system prompt）、记忆投毒或数据外传句式。
- `book-to-skill/tools/scan_generated_skill.py` 自身即包含 disregard-system、exfiltration 形状的正则扫描器，属防御代码，不是风险载荷。
- `quarkclouddrive/scripts/install.sh` 含 Linux `curl | sudo apt/yum` 安装链；macOS（arm64）分支不执行，属安装期供应链项，仅在手动运行安装脚本时生效。
- filesystem MCP 的目录参数仍是占位符 `/path/to/your/projects`，未授予真实目录，不存在过宽文件授权。

### F. 本机不适用的扫描面

- **基础设施 CVE 指纹扫描**：本地无 Ollama / ComfyUI / vLLM 等 AI Web 服务在监听。
- **模型越狱评测**：本地未对外提供 LLM API；被评测对象不在本地 CLI 可达范围。
- **Agent 平台工作流扫描**：未接入 Dify / Coze 等运行中的 Agent 编排平台。
- 运行端口实测：8790（liquidloop-memory SSE）、8899（`~/.llops/llops_server.py`，非液环仓库代码）、两个本地 node 端口；无第三方推理服务。

## 4. 已执行处置（2026-12-13，授权后落地）

1. **MCP 配置权限**：claude `mcp-servers.json`、workbuddy `.mcp.json` 由 `644` 收紧为 `600`；三个配置文件当前权限一致。
2. **A2 `quick_scan.py:88-103`**：shell 字符串改为 argv 列表调用；新增 `_valid_douyin_url`，仅放行 http/https 且主机为 `douyin.com` 或 `*.douyin.com`；6 组用例（含外链拼接、`file://`、`javascript:`）全部判定正确。
3. **A3 `junshi.py`**：六个子命令的 shell 字符串全部改为 argv 列表；`cd ORCH_DIR` 由 `cwd=` 参数替代；Tabbit JS 改走 stdin，不再经 heredoc 进 shell。
4. **A5 `executor.py:cmd_cleanup`**：四处 `os.system` f-string 改为 `subprocess.run` argv 列表。
5. **附带 A4 `fetch_douyin.py`**：`_run` 与 nodejs/finish 调用一并改为 argv 列表；junshi 活动脚本内已无 `shell=True` 与 `os.system`（`py_compile` 通过，grep 复核 0 残留）。
6. **A1 bash 工具**：本轮保留为 Agent 能力，未加命令白名单；后续如需加固再单独评估。
7. MCP 的 npm / uvx 包版本与 lockfile / 包哈希核对，属运行期供应链检查，不在静态代码改动范围。

### 验证记录

- core 回归：`670 passed, 3 xfailed, 0 failed`（2026-12-13 复核 12.76s）。
- junshi 闸门测试：`test_registry_gates.py` 6 passed（2026-12-13 复核 0.06s）。
- 改动文件：`junshi/orchestrator/quick_scan.py`、`junshi/orchestrator/junshi.py`、`junshi/orchestrator/fetch_douyin.py`、`junshi/miaoshou/skills/junshi-research/scripts/executor.py`；core 仓库代码未改动。
- 改动未 commit（沿用既有未授权边界）。

## 5. 残余未决项

- 提示词语义级注入：活动本地 Skill、验证模板与 executor 本地补全路径已静态复核；本地补全 prompt 来自 CLI argv，未拼接外部调研文本，`reports/` 与备份目录按不可信数据处理。残留：未做语义级红队用例与上下文分隔对抗测试，关键词扫描本身会漏判。
- `~/.llops/llops_server.py`（8899）：2026-12-13 已做静态复核。仅绑定 127.0.0.1；token 文件 600；`/exec` 使用固定 argv 白名单，label 类命令受 `com.feixubuke.` / `com.marvis.` 前缀限制；未发现 `shell=True`、`os.system` 或硬编码密钥。残留加固点：token 比较非常量时间；mesh 消息文件无 schema 校验；未做运行期渗透测试。该文件不属于液环仓库，本轮未改动。
- MCP 供应链：2026-12-13 已离线盘点三份配置的启动命令（npx / uvx / 本地二进制 / node / python 模块）；配置文件权限均为 600；配置层未发现版本锁定 lockfile，`@latest` / `-y` 启动项版本可变。残留未决：依赖树漏洞、发布者完整性与包哈希需结合 registry、安全公告与安装缓存另行核对，静态代码扫描无法覆盖。
- 2026-12-13 本轮新增仅限审计实验脚本、OOD 探针 JSONL 与文档；生产模块（`liquid_loop/`、`liquid_loop_orchestrator/`）未改动，回归结果见第 4 节验证记录。
