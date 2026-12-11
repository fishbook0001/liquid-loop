"""用通用同义替换扩增规则句，造「同一规则的两种说法」训练对。

两条自我约束：
1. 同义表只收通用词，不含 C16 的特征词（发布/上线/staging/tag/用例/测试），
   保证 C16 是真正的留出集，评出来的数字不是自证。
2. 按原始句子划分 train/val，同一句子的变体不跨集。

输出 pairs_synth.jsonl，格式与 build_pairs.py 一致，供 train.py 直接读。
"""

from __future__ import annotations

import itertools
import json
import random
from pathlib import Path

HERE = Path(__file__).parent
CASES = Path("/Volumes/Fishbook/液环/liquidloop-core/experiments/rule_supersession/cases.json")
OUT = HERE / "pairs_synth.jsonl"
HOLDOUT = "C16"

# 通用规范语替换表：刻意不含「发布/上线」「用例/测试」等 C16 特征词
SYN = [
    ("必须", ["需要", "一定要", "务必"]),
    ("先", ["首先", "事先"]),
    ("全部", ["全都", "所有"]),
    ("通过", ["过关", "合格"]),
    ("允许", ["可以", "能够"]),
    ("禁止", ["不允许", "严禁"]),
    ("不得", ["不能", "不可"]),
    ("立即", ["马上", "立刻"]),
    ("检查", ["核查", "核对"]),
    ("记录", ["登记", "留存"]),
    ("删除", ["清除", "移除"]),
    ("备份", ["存档", "留存副本"]),
    ("每天", ["每日", "天天"]),
    ("超过", ["超出", "大于"]),
    ("失败", ["不成功", "出错"]),
    ("处理", ["处置", "应对"]),
    ("重试", ["再试", "重新尝试"]),
    ("保留", ["留存", "保存"]),
    ("执行", ["运行", "跑"]),
    ("确保", ["保证", "确认"]),
    ("应该", ["应当", "需要"]),
    ("如果", ["要是", "一旦"]),
    ("然后", ["之后", "接着"]),
    ("至少", ["最少", "不少于"]),
    ("最多", ["至多", "不超过"]),
    ("每次", ["每一回", "每轮"]),
    ("最后", ["最终", "末尾"]),
    ("开始", ["启动", "动手"]),
    ("结束", ["完成", "收尾"]),
    ("写入", ["写进", "记入"]),
    ("读取", ["读出", "取回"]),
    ("发送", ["发出", "提交"]),
    ("接收", ["收到", "拿到"]),
    ("使用", ["用", "采用"]),
    ("配置", ["设定", "设置"]),
    ("升级", ["更新", "迭代"]),
    ("修复", ["修好", "改正"]),
    ("原因", ["根因", "缘由"]),
    ("结果", ["产出", "输出"]),
    ("方案", ["办法", "做法"]),
    ("规则", ["约定", "规矩"]),
    ("标准", ["要求", "口径"]),
    ("所有", ["全部", "各个"]),
    ("直接", ["干脆", "径自"]),
    ("仅", ["仅仅", "只"]),
]


def variants(text: str, rng: random.Random, n: int = 8) -> list:
    """枚举式生成：把命中的同义词位做组合替换，而不是随机采。
    随机采会导致大量句子只出 1-2 个变体，正例量与种子数绑死。"""
    hits = [(w, alts) for w, alts in SYN if w in text]
    if not hits:
        return []
    hits = hits[:3]  # 最多同时改 3 处，避免语义漂移
    combos = list(itertools.product(*[[w] + alts for w, alts in hits]))
    out = []
    for combo in combos:
        s = text
        for (w, _), rep in zip(hits, combo):
            s = s.replace(w, rep, 1)
        if s != text and s not in out:
            out.append(s)
        if len(out) >= n:
            break
    return out


def main() -> None:
    raw = json.loads(CASES.read_text(encoding="utf-8"))
    cases = raw["cases"] if isinstance(raw, dict) and "cases" in raw else raw
    rng = random.Random(0)

    seeds = {}   # case_id -> [原句...]
    for c in cases:
        if c["id"] == HOLDOUT:
            continue
        seeds[c["id"]] = [e["content"] for e in c["entries"]]

    # 句子级划分
    all_sents = [(cid, s) for cid, ss in seeds.items() for s in ss]
    rng.shuffle(all_sents)
    cut = int(len(all_sents) * 0.8)
    split_of = {s: ("train" if i < cut else "val") for i, (_, s) in enumerate(all_sents)}

    rows = []
    packed = []
    for cid, sents in seeds.items():
        for s in sents:
            vs = variants(s, rng)
            if not vs:
                continue
            split = split_of[s]
            for v in vs:
                rows.append({"a": s, "b": v, "label": 1, "hard": False, "split": split})
                packed.append((split, cid, v))

    # 负例：不同 case 的说法配对
    for split in ("train", "val"):
        pool = [x for x in packed if x[0] == split]
        n_pos = sum(1 for r in rows if r["split"] == split)
        for _ in range(n_pos):
            for _ in range(20):
                (_, c1, v1), (_, c2, v2) = rng.sample(pool, 2)
                if c1 != c2:
                    hard = bool(set(v1) & set(v2)) and len(set(v1) & set(v2)) > 6
                    rows.append({"a": v1, "b": v2, "label": 0, "hard": hard, "split": split})
                    break

    rng.shuffle(rows)
    with OUT.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    tr = sum(1 for r in rows if r["split"] == "train")
    va = sum(1 for r in rows if r["split"] == "val")
    print(f"总 {len(rows)} → {OUT.name} | train {tr} val {va} | 正例 {sum(r['label'] for r in rows)}")
    print(f"留出 {HOLDOUT} 未参与")


if __name__ == "__main__":
    main()