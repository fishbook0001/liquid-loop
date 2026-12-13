# 意图标签边界与泄漏台账（只读审计 · 第 4 步前置，不改训练样本）

- 数据源：`experiments/intent_engine/live/intent_labels.jsonl`（118 条，标注为模型单句判断、未经人工复核）
- 口径：本台账只做重复 / 原型原话泄漏清点与类目边界记录；不生成新标签、不重训分类器。

## 重复文本
- 总条数 118；唯一文本 111；重复 7 条。
- `好` ×3 labels=['confirm', 'confirm', 'confirm']
- `批准落+蒸` ×3 labels=['confirm', 'confirm', 'confirm']
- `落+蒸` ×2 labels=['confirm', 'confirm']
- `蒸馏` ×2 labels=['continue', 'continue']
- `调研一下` ×2 labels=['execute', 'execute']

## 原型 exemplar 原话泄漏（校准集含原型例句）
- 命中 9 条；这些句子与 `userintent.EXEMPLARS` 字面相同，分类时近似见过答案，不能计入校准覆盖率。
- `不用 你的判断偏差有但不大 以后注意严谨性` label=['correct']
- `好` label=['confirm', 'confirm', 'confirm']
- `好` label=['confirm', 'confirm', 'confirm']
- `好` label=['confirm', 'confirm', 'confirm']
- `批准落+蒸` label=['confirm', 'confirm', 'confirm']
- `批准落+蒸` label=['confirm', 'confirm', 'confirm']
- `批准落+蒸` label=['confirm', 'confirm', 'confirm']
- `接受你的建议` label=['confirm']
- `深度打扫战场` label=['meta']

## 类目样本分布（小类分位数无统计意义）
- `execute`：40
- `source`：29
- `confirm`：13
- `correct`：11
- `query`：10
- `discuss`：5
- `continue`：5
- `expand`：3
- `meta`：2

## 待裁定边界（来自审计 REPORT.md 16 条分歧）
- `correct / meta / discuss`：纠正事实 vs 改工作方式 vs 征询判断，定义重叠。
- `execute / expand`：执行既定方案 vs 在方案上追加要素。
- `continue / execute`：推进未完事项 vs 下达全量动作。
- `reset`：训练样本为 0，零样本类目，分类器无法学到区分。

## 清洗口径（`clean_calibration.py`，附加参考集，不进生产 / 训练路径）

- 脚本：`experiments/intent_engine/audit_20261212/clean_calibration.py`（`.venv/bin/python` 运行，仅用标准库；幂等，重复运行产物字节一致）。
- 输入：`experiments/intent_engine/live/intent_labels.jsonl`（只读；`_meta` 行原样存入台账元数据，不改写、不回写 live）。
- 产物：
  - `experiments/intent_engine/audit_20261212/calibration_clean.jsonl`：清洗后保留行（仅 label 行，按原 `i` 升序）。
  - `experiments/intent_engine/audit_20261212/calibration_clean_ledger.json`：被移除行台账（原 `i` / `text` / `label` / 移除原因 / 首现行 `first_i` / 保留行 `kept_i`）+ 汇总计数 + 原始 `_meta`。
- 清洗规则：
  1. 按 `text` 去重：同一文本保留首次出现行，后续重复行记 `duplicate`。
  2. 原型原话泄漏：`text.strip()` 与 `userintent.EXEMPLARS` 逐字相同的行记 `exemplar_leak`；首现行若泄漏同样剔除。
  3. 两类同时命中记 `duplicate+exemplar_leak`。

### 计数对账（与上方重复 / 泄漏清单闭合）

| 口径 | 数值 |
|---|---|
| label 输入行数 | 118 |
| 唯一文本数 | 111 |
| 重复移除行 `duplicate` | 7 |
| 泄漏移除行 `exemplar_leak` | 9 |
| 两类重叠行（行级） | 4 |
| 移除合计（并集） | 12 |
| 清洗后保留行 | 106 |

闭合校验：`118 = 106 + 12`；`7 + 9 − 4 = 12`（脚本内断言，不平即报错、不产出台账）。

- 重叠说明：文本级重叠为两组——`好` ×3、`批准落+蒸` ×3；行级上首现行仅记 `exemplar_leak`，后续 4 行记 `duplicate+exemplar_leak`。
- 清洗边界（硬约束）：
  - 不重训分类器；不生成软标签或概率校准标签；不改动 `live/head.npz`。
  - 清洗集仅为审计附加参考；`train_head.py`、`conformal_check.py`、`labelnoise.py`、`audit.py`、`scripts/build_label_ledger.py` 仍只读取原始 `live/intent_labels.jsonl`，未切换到清洗产物，也没有任何生产分类路径引用本目录产物。
  - 漂移校准（conformal 阈值、在线漂移监测）属后续步骤，本清洗包不包含。
- 未覆盖事项（不在本包交付范围）：样本扩充与外部来源补样；软标签生成；16 条标签分歧的人工复核；`reset` 零样本类目补样。
