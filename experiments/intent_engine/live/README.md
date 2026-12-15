# live/ 目录

这里放离线实验的输入输出。生产路径不引用本目录任何文件。

## head.npz —— 已失效，勿当资产复用（2026-12-15）

42KB，2026-12-12 生成，是意图线性头的权重。

**它已经不能用了。** 权重吃 512 维输入，那 512 维来自 bge-small-zh-v1.5 的句向量。
bge 已按「零 LLM、零向量依赖」铁律整体下线，覆写判定改为字面骨架 bigram Dice
（`liquid_loop/intent/matcher.py`），该判据刻意不提供 `embed()`——向量是这套设计的对立面。

于是这份权重没有可接的输入，`train_head.py` 一跑就抛 AttributeError，已在文件头冻结。

要重启线性头这条线，前提是���给出一种零依赖、确定性的定长特征（例如骨架 bigram 的
哈希桶计数），再重训、再重跑留出集评估。旧的 72.0% 准确率与 2.34 平均集合大小
来自废特征空间，不能拿来当新方案的成绩单。

保留文件而不删除，是为了这条线重启时能对比新旧口径。它不代表任何可用能力。

## 其他文件

- `intent_labels.jsonl` —— 单句标注集，118 条，未人工复核（训练头的输入）
- `supersede_set.json` / `rewrite_set.json` / `ab_three_state.json` —— 判定器对撞用例
- `replay_context.json` / `latest.json` —— 回放与最近一次运行的记录
