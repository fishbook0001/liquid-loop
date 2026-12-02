# Liquid Loop 本地服务层模块拓扑

> **定位澄清**：本服务层是液环的**共享本地后端**，供多个本地智能体（Marvis、Vera 等）共同消费。
> `marvis_memory/` 目录命名是历史遗留（首个接入者是 Marvis），**不代表 Marvis 专属**。
>
> 目录：`/Users/feixubuke/Projects/marvis_memory/`
> 服务端口：8700（MCP SSE, launchd KeepAlive） + 8791（HTTP API, 5-Insights）

---

## 双端口架构

```
                    ┌─────────────────────────────┐
    外部 Agent ───→ │  8700 MCP SSE (stdio/HTTP)   │ ← launchd KeepAlive
       MCP 调用     │  marvis_liquid_loop_server   │
                    │  ll_server_transport.py      │
                    └──────────────┬──────────────┘
                                   │
                    ┌──────────────▼──────────────┐
                    │     ll_server_tools.py        │
                    │     22 个 MCP 工具 handler    │
                    │  remember / recall / delete   │
                    │  dissolve / list / undo 等    │
                    └──────────────┬──────────────┘
                                   │
          ┌────────────────────────┼────────────────────────┐
          │                        │                        │
   ┌──────▼──────┐         ┌───────▼───────┐        ┌──────▼──────┐
   │ ll_remember │         │   ll_recall    │        │ ll_govern   │
   │   _core     │         │               │        │   ance      │
   │ 写入主路径   │         │ 召回+赫布共激活 │        │ delete/dis  │
   │ 锚点聚类    │         │ JANUS/B1增强   │        │ solve/audit │
   │ 即时觉醒    │         │ 实体精确匹配   │        │ 即时觉醒    │
   └──────┬──────┘         └───────┬───────┘        └──────┬──────┘
          │                        │                       │
          └────────────────────────┼───────────────────────┘
                                   │
                    ┌──────────────▼──────────────┐
                    │     ll_core.py (数据核心)     │
                    │  Memory / Anchor / Evidence  │
                    │  授权 / 配额 / 反证轨 / 共识  │
                    └──────────────┬──────────────┘
                                   │
                    ┌──────────────▼──────────────┐
                    │     state.json (持久化)        │
                    │  ~/.liquidloop/memory/.liquid │
                    └─────────────────────────────┘

                    ┌─────────────────────────────┐
    外部 HTTP ────→ │  8791 HTTP API (5-Insights)  │
      /metrics     │  liquid_loop_5insights_api   │
      /recall      │  insight_write_side          │
                    └─────────────────────────────┘
```

---

## 模块清单

### 核心服务层

| 模块 | 行数 | 职责 |
|------|------|------|
| `marvis_liquid_loop_server.py` | 65 | launchd 服务壳（KeepAlive 自动重启）|
| `ll_server_transport.py` | 337 | HTTP/SSE 端点路由，5 个守护线程 |
| `ll_server_tools.py` | 614 | 22 个 MCP 工具 handler（全部接通）|

### 三大业务引擎

| 模块 | 行数 | 职责 |
|------|------|------|
| `ll_remember_core.py` | ~30K | 写入主路径 + 即时觉醒 + 锚点聚类 + 原理推导 |
| `ll_recall.py` | ~500 | 召回排序 + 赫布共激活 + JANUS 奖励倾斜 + B1 增强 |
| `ll_governance.py` | ~300 | delete/dissolve/audit + 治理审计链 |

### 感知与监控

| 模块 | 职责 |
|------|------|
| `orc_probe.py` | 5-Insights 健康探针 + 机制注册健康检查 |
| `orc_config.py` | 机制调度配置（hebbian / regeneration / reweight 等）|
| `loop_kernel.py` | MetaRSI 统一循环（gated 30 cycle 一次）|

### 召回增强

| 模块 | 职责 |
|------|------|
| `recall_query.py` | 查询级多策略召回（同义词扩展+共识+RAID）|
| `recall_core.py` | 离线巩固钩子 + 差异检索 + 意象重构 |
| `ll_recall_level.py` | 三级渐进召回（L1索引/L2因果/L3全文）|
| `ll_context_compress.py` | 长上下文分层压缩治理 |

### 后台任务

| 模块 | 职责 |
|------|------|
| `anchor_lifecycle_maintain.py` | 锚点 TTL / 老化 / 探活 |
| `distill_quality_tracker.py` | 蒸馏质量跟踪 |
| `memprobe.py` | 运行时内存健康探针 |

### 命名约定

- `ll_` 前缀 = Liquid Loop 服务层模块（区别于 `liquid_loop/` 包的纯核心）
- `marvis_memory/` 目录 = 历史遗留命名（Marvis 是首个接入者，但**不代表 Marvis 专属**），实为液环共享后端
- `marvis_liquid_loop_server.py` 文件名 = 为 launchd Label 兼容性保留的历史命名，实际是液环 8700 共享服务入口
- `liquid_loop.` 前缀 = 液环核心包（`/Users/feixubuke/liquid-loop/liquid_loop/`）

---

## 依赖链路

```
marvis_liquid_loop_server
    └→ ll_server_transport
        └→ ll_server_tools
            ├→ ll_remember_core  (写入)
            ├→ ll_recall          (召回)
            ├→ ll_governance      (治理)
            └→ ll_core            (核心数据模型)

liquid_loop_5insights_api (8791)
    └→ insight_write_side
        ├→ HebbianAssociation   (赫布共激活)
        └→ RegenerationMetrics  (再生指标)
```

---

## 部署信息

- **8700 服务**：`launchd` KeepAlive 自动重启，Label=`com.liquidloop.memory-server`
- **8791 服务**：独立启动（`python liquid_loop_5insights_api.py`）
- **环境变量**：参见 `docs/ENVIRONMENT_VARS.md`
- **工作区**：`~/.liquidloop/memory/`（`LL_MEM_ROOT` 可覆盖）
