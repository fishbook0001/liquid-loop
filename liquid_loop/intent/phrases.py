"""承接 / 确认 / 追加 / 回指短语的单一共享词表。

## 槽位
- ``CONTINUE`` 推进未完事项；``SAME`` 重复上一轮做法；``CONFIRM`` 确认批准；``EXPAND`` 在已有约束上追加。

## 现行规则
- 集合为 frozenset，纯字面、无模型依赖；context、coupling_gate、intent_plan 共用本表，
  避免同一承接短语多处漂移。
"""

from __future__ import annotations

# 推进未完事项
CONTINUE = frozenset({
    "继续", "接着", "下一步", "然后", "再来", "往下", "往下走",
    "接着来", "接着做", "继续做", "往下推进",
})

# 重复上一轮做法
SAME = frozenset({"同上", "照旧", "还是那个", "一样", "同样", "照这个", "按这个来"})

# 确认 / 批准
CONFIRM = frozenset({"好", "好的", "接受", "批准", "确认", "同意"})

# 在已有约束上追加
EXPAND = frozenset({"补充", "另外", "追加", "拓宽", "再加", "再补", "加一条", "补充一点"})

# 必须回到上下文解指的代词
ANAPHOR = frozenset({
    "这个", "那个", "它", "它们", "这", "那", "上面", "上述",
    "前面", "刚才", "之前说的", "那个东西", "此", "该",
})

# coupling_gate / 规划层口径：承接 pending 的 continue 含「重复上一轮」短语。
CONTINUE_OR_SAME = CONTINUE | SAME
