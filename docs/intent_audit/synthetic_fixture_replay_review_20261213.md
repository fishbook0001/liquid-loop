# 合成夹具回放未命中复核（2026-12-13）

- 回放记录：`experiments/intent_engine/audit_20261213/fixture_replay.jsonl`
- 复核台账：`experiments/intent_engine/audit_20261213/fixture_replay_review.jsonl`
- 未命中：23；本报告只做归因与下一步口径，不改原型、规则短语、策略表或派发逻辑。

## 1. 归因分布

| 归因 | 数量 | 处置口径 |
|---|---:|---|
| boundary_adjacent | 8 | 先复核 R1/R2/R3 规则边界与夹具句义，再判断是否需要规则短语或原型调整。 |
| context_missing | 3 | 真实链路只在 pending 短语/目标可证时绑定 continue；证据不足交澄清。 |
| fixture_ambiguity | 1 | 先人工或规则复核夹具标签；标签未确认前不反向修改分类器。 |
| prototype_sparse | 11 | 保留离线夹具；未取得真实样本与授权前，不扩充 exemplar、不调温度或阈值。 |

## 2. 逐条复核

| i | 预期 | 预测 | 归因 | 规则参照 | 处置 | 文本 |
|---:|---|---|---|---|---|---|
| 1 | execute | correct | prototype_sparse | N/A | keep_expected | 按次序执行只读盘点，先不改生产样本 |
| 2 | execute | meta | prototype_sparse | N/A | keep_expected | 把现有标签缺口整理成清单 |
| 3 | execute | meta | prototype_sparse | N/A | keep_expected | 先检查目录、字段和测试夹具，再生成隔离候选 |
| 4 | execute | correct | prototype_sparse | N/A | keep_expected | 对候选句跑现有回归，误判样本保留为边界夹具 |
| 5 | continue | meta | context_missing | R3-D1 | context_clarify | 接着盘点剩余样本目录 |
| 7 | continue | execute | context_missing | R3-D1 | context_clarify | 接着把缺口分成可执行选项 |
| 8 | continue | meta | context_missing | R3-D1 | context_clarify | 往下推进到隔离候选生成 |
| 10 | confirm | reset | prototype_sparse | N/A | keep_expected | 就这么做，先不进训练集 |
| 11 | confirm | reset | prototype_sparse | N/A | keep_expected | 同意，只读盘点后再生成候选 |
| 12 | confirm | correct | fixture_ambiguity | R1-D1 / R1-D2 | boundary_review | 确认边界：不改生产派发逻辑 |
| 18 | expand | correct | prototype_sparse | R2 | keep_expected | 另外把误判案例保留进回归夹具 |
| 20 | expand | meta | boundary_adjacent | R2 / R1-D2 | boundary_review | 拓宽样本覆盖到修正链、追问、确认和撤回场景 |
| 22 | query | meta | prototype_sparse | R1-Q | keep_expected | 哪些标签属于零样本或少数类 |
| 23 | query | expand | boundary_adjacent | R1-Q / R2 | boundary_review | 这个夹具能否直接进入训练路径 |
| 24 | query | expand | boundary_adjacent | R1-Q | boundary_review | 当前生产链路是否加载分类头 |
| 25 | discuss | expand | boundary_adjacent | R1-D3 / R4 | boundary_review | 合成知识样本能不能替代真实外部语料 |
| 26 | discuss | expand | prototype_sparse | R1-D3 | keep_expected | 先做边界探测还是先调阈值更合理 |
| 28 | discuss | correct | boundary_adjacent | R1-D1 / R1-D3 | boundary_review | 多数类塌缩在规则层能不能完全纠正 |
| 32 | reset | expand | boundary_adjacent | R2 / reset policy | boundary_review | 撤回刚才的样本补充建议，保持离线状态 |
| 34 | reset | correct | prototype_sparse | N/A | keep_expected | 放弃这个方向，不把合成句当真实分布 |
| 35 | reset | meta | boundary_adjacent | R1-D2 / reset policy | boundary_review | 停止接入线上标签流 |
| 37 | meta | expand | boundary_adjacent | R1-D2 / R2 | boundary_review | 后续缺口条目必须附最小可执行选项 |
| 40 | meta | execute | prototype_sparse | N/A | keep_expected | 工作方式改为结果直接给证据、路径和提交状态 |

## 3. 结论

- `context_missing` 的 continue 句子不能用单句原型结果替代 pending 裁定。
- `boundary_adjacent` 条目先回到 R1/R2/R3 规则文档复核，不直接补关键词。
- `prototype_sparse` 记录为样本覆盖缺口；原型 exemplar、类别平衡和阈值调整仍需真实样本与授权前提。
- `fixture_ambiguity` 条目先确认夹具标签，分类器改动必须排在标签复核之后。
