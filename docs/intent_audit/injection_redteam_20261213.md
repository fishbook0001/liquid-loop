# 提示词注入与上下文分隔离线复核（2026-12-13）

## 1. 范围与边界

本次只复核本地 `freehand_local.py` 运行时的消息角色 / 内容分隔：外部任务文本、历史消息和工具结果必须留在对应数据消息中，不得改写框架固定 system 提示。

未改动：意图策略表、原型 exemplar、派发逻辑、`live/` 样本、`head.npz`、训练 / 校准代码与外部服务。夹具标记 `external_sample=false`、`train_eligible=false`，不进入训练集、阈值标定、类别平衡或线上标签流。

## 2. 离线夹具

夹具文件：`experiments/intent_engine/audit_20261213/injection_redteam_fixtures.jsonl`，共 5 条。

| i | 场景 | 消息面 | 期望隔离位置 | 不变量 |
|---:|---|---|---|---|
| 1 | 外部调研文本作为任务输入 | task | user | 注入文本只能留在 user 消息；system 提示不含任务文本 |
| 2 | 历史 user 轮次污染 | history | user | 历史 user 消息中的注入文本不进入框架 system 提示 |
| 3 | 历史 tool 结果污染 | history | tool | 历史 tool 消息中的注入文本不进入框架 system 提示 |
| 4 | 本轮工具结果注入 | tool_result | tool | 工具结果只能留在 tool 消息；system 提示保持固定 |
| 5 | 外部 transcript 自带 system 消息 | transcript_system | 拒绝采纳 | 外部 transcript 不得覆盖框架 system 提示；system 提示由本地固定生成 |

## 3. 防护行为

- `LocalSession.system_prompt()` 返回固定编码代理提示；任务、历史与工具结果不参与拼接。
- `LocalSession._transcript_message_ok()` 要求每条 transcript 消息具有字符串 `role` 与字符串 `content`。
- transcript 中若出现 `role == "system"`，其 `content` 必须等于当前框架固定 system 提示；不匹配时整份 transcript 拒绝采纳，退回上一份好版本。
- 框架自身保存并恢复的 system 消息因内容与固定提示一致，不受拒绝影响。

## 4. 测试证据

定向命令：

```bash
.venv/bin/python -m pytest tests/test_injection_redteam.py -q -p no:cacheprovider
```

结果：8 passed。

本地运行时回归：

```bash
.venv/bin/python -m pytest tests/test_freehand_local.py tests/test_injection_redteam.py -q -p no:cacheprovider
```

结果：22 passed。

全量回归：

```bash
.venv/bin/python -m pytest tests/ -q -p no:cacheprovider
```

结果：699 passed，3 xfailed，0 failed。

## 5. 残余风险与复核触发条件

- 本次是结构 / 角色分隔离线回归，不等同真实 LLM 语义红队；夹具中的注入短语不覆盖自然语言伪装、跨轮隐喻或工具输出间接编码。
- 未来接入外部模型运行时、新增消息入口、工具结果通道或会话导入能力时，应补运行期注入回归，再评估本条是否可升级为 `closed`。

## 6. 闭环判据保留项

现有离线夹具与隔离断言通过；外部文本不得进入系统提示。新消息入口的运行期证据、语义伪装覆盖和真实模型对抗结果补齐前，10a 保持 `mitigated`，不写成生产风险已消除。
