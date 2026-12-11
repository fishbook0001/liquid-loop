"""槽位规则 vs 语义判据，在真实文档样本上对比。

⚠️ 口径提醒：pairs_real.jsonl 的 62 对大部分不是「同一条规则的两种自然语言措辞」，
而是同一句在 Markdown 表格 / JSON 字段 / 代码注释 / 正文里各存一份的副本。
执行单遍替换与格式清洗后只剩 8 对，人工复核约 3 对算是真正的跨措辞改写。
所以本脚本的数字只能当方向参考，不能当能力证明；真正的评测基准仍是 18 case。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from liquid_loop.intent.semantic import SemanticMatcher
from liquid_loop.rar import slot_same_rule

BASE = Path("/Volumes/Fishbook/液环/liquidloop-core/experiments")


def main():
    fn = "pairs_real_clean.jsonl" if "--clean" in sys.argv else "pairs_real.jsonl"
    pairs = [json.loads(l) for l in (BASE / "intent_engine" / fn).open(encoding="utf-8")]
    cases = json.loads((BASE / "rule_supersession/cases.json").read_text(encoding="utf-8"))["cases"]
    m = SemanticMatcher()

    # 正例：62 对真实同规则双表述
    slot_hit = sem_hit = 0
    both_miss = []
    for p in pairs:
        a, b = p["a"], p["b"]
        s1 = slot_same_rule(a, b) or slot_same_rule(b, a)
        s2 = m.judge(a, [b])[0] or m.judge(b, [a])[0]
        slot_hit += s1
        sem_hit += s2
        if not s1 and not s2:
            both_miss.append((a, b))
    n = len(pairs)
    print(f"真实正例 {n} 对：")
    print(f"  槽位规则召回 {slot_hit}/{n} = {slot_hit/n:.1%}")
    print(f"  语义判据召回 {sem_hit}/{n} = {sem_hit/n:.1%}")

    # 负例：对照组新写入 vs 旧记忆，两边都不该判覆写
    slot_fp = sem_fp = 0
    total = 0
    for c in cases:
        if c.get("new_key"):
            continue
        new = c["write_probe"]["content"]
        for e in c["entries"]:
            total += 1
            if slot_same_rule(new, e["content"]) or slot_same_rule(e["content"], new):
                slot_fp += 1
            if m.judge(new, [e["content"]])[0] or m.judge(e["content"], [new])[0]:
                sem_fp += 1
    print(f"\n对照组 {total} 次比对（均不应覆写）：")
    print(f"  槽位规则误覆写 {slot_fp}/{total}")
    print(f"  语义判据误覆写 {sem_fp}/{total}")

    if both_miss:
        print(f"\n两者都漏的 {len(both_miss)} 对（前 5）：")
        for a, b in both_miss[:5]:
            print(f"  A: {a}\n  B: {b}")


if __name__ == "__main__":
    main()