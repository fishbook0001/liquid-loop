"""从 junshi registry 构造「说法等价性」训练集。

标签来源：同一实体的不同触发词，必然指向同一概念 —— 这是天然真标签，
不是人工标注，也不是模型蒸馏。

负例取不同实体。其中字面有交集的单独标 hard，用来观察模型是否只是在
学字面重叠。

按实体切分 train/val：同一实体的对不会跨集合，避免同实体泄漏。

输出 pairs.jsonl，每行：{"a":..,"b":..,"label":0/1,"hard":bool,"split":"train/val"}
"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

REGISTRY = Path("/Volumes/Fishbook/液环/junshi/junshi_registry.json")
OUT = Path(__file__).with_name("pairs.jsonl")

_CJK = re.compile(r"[\u4e00-\u9fff]")
_DROP = {"/", " ", "", "n/a", "none", "-"}


def clean(t) -> str | None:
    s = str(t).strip().lower()
    if len(s) < 2 or s in _DROP or not _CJK.search(s):
        return None
    return s


def load_entities() -> dict:
    items = json.loads(REGISTRY.read_text(encoding="utf-8"))["items"]
    ent = {}
    for it in items:
        s = {x for x in (clean(t) for t in (it.get("triggers") or [])) if x}
        name = clean(it.get("name", ""))
        if name:
            s.add(name)
        if len(s) >= 2:
            ent[it["id"]] = sorted(s)
    return ent


def build(seed: int = 0) -> list:
    ent = load_entities()
    rng = random.Random(seed)
    ids = sorted(ent)
    rng.shuffle(ids)

    cut = int(len(ids) * 0.8)
    split_of = {i: ("train" if n < cut else "val") for n, i in enumerate(ids)}

    rows = []
    # 正例：同实体两两
    for eid, phrases in ent.items():
        for i in range(len(phrases)):
            for j in range(i + 1, len(phrases)):
                a, b = phrases[i], phrases[j]
                rows.append({"a": a, "b": b, "label": 1, "hard": False,
                             "split": split_of[eid], "eid": eid})

    # 负例：每个正例配一对异实体说法，保持 1:1
    n_pos = len(rows)
    for _ in range(n_pos):
        e1, e2 = rng.sample(ids, 2)
        a = rng.choice(ent[e1])
        b = rng.choice(ent[e2])
        hard = bool(set(a) & set(b)) or a in b or b in a
        rows.append({"a": a, "b": b, "label": 0, "hard": hard,
                     "split": split_of[e1], "eid": f"{e1}|{e2}"})

    rng.shuffle(rows)
    return rows


def main() -> None:
    rows = build()
    with OUT.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    tr = [r for r in rows if r["split"] == "train"]
    va = [r for r in rows if r["split"] == "val"]
    print(f"总 {len(rows)} 对 → {OUT}")
    print(f"train {len(tr)} | val {len(va)}")
    print(f"正例 {sum(r['label'] for r in rows)} | 负例 {sum(1-r['label'] for r in rows)}")
    print(f"难负例(字面有交集) {sum(1 for r in rows if r['hard'])}")


if __name__ == "__main__":
    main()