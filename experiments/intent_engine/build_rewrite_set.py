"""用本地 4B 生成「真改写」评估集：术语换、句式换，但语义仍是同一条规则。

为什么非用它不可：同义词替换出来的句子和原句共享大部分字面，测出来召回 100%、
分数 0.99+，那是无效结果。真正的改写长这样——
  原：所有报告只用 Markdown 格式，结论写在最前面
  改：所有输出须采用 Markdown 格式，并将结论置于首位
字面重叠低得多，才测得出判别力。

设计约束：
  1. 一次加载模型，批量生成。每条重载一次要 40s，43 条就是半小时，不划算。
  2. 支持续跑：已经生成过的规则直接跳过，中断后重跑不重复花钱。
  3. 只生成、不评估。评估归 recall_real 管，两者别掺在一起。
  4. 生成完不自动采信。模型可能把规则改歪（漏掉限定条件、改错数值），
     所以落盘时标 verified=False，要抽样人工过一遍才能当正例用。

"""
用法：python3 build_rewrite_set.py --limit 10

结论：这条路走不通，脚本留档不再迭代。
--------------------------------------
Qwen3.5-4B-MLX-4bit 面对 300–550 字的真实规则，无论提示词怎么强调「保留每一个数字、
不要概括」，输出都会退化成摘要或开头截断，实例如下：
  原文 Marvis 自主决策协议（R18）……
  输出「Marvis 自主决策协议（R18） | > 目的：在确立边」
即使加「保留全部数值、不要缩写」四条硬约束，5 条样本里 0 条可用。根因是 4B 在
4bit 量化下的长文本指令遵循能力不足，不是提示词问题。

因此「语义等价但字面差异大」这类正例当前造不出来，也就不作为评估项。
gate.py 里 C6/C7 两个 case 的 xfail 与此对应——那是模型的判别能力边界，
同样是模型能力问题。等有更强本地模型再回到这张表。
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

OUT = Path(__file__).parent / "live" / "rewrite_set.json"
MODEL = "/Volumes/Fishbook/models/Qwen3.5-4B-MLX-4bit"

PROMPT = (
    "把下面这条规则换一种说法重写。要求：\n"
    "1. 换掉术语和措辞，调整句式语序；\n"
    "2. **原文里出现的每一个数字、日期、阈值、单位都必须原样保留，一个都不许改**；\n"
    "3. 不改任何条件、适用范围、否定关系；\n"
    "4. 仍是同一条规则的同一要求，不是新规则，也不是摘要；\n"
    "5. 只输出改写后的完整句子，不要解释，不要加引号，不要概括缩写。\n\n"
    "原文：{src}\n改写："
)


def load_done(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return {x["id"]: x for x in data.get("items", [])}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=10, help="本次最多生成几条")
    a = ap.parse_args()

    from experiments.intent_engine.live_test import load_rules

    rules = load_rules()
    done = load_done(OUT)
    todo = [r for r in rules if r["id"] not in done][: a.limit]
    print("规则 %d 条，已完成 %d，本次做 %d" % (len(rules), len(done), len(todo)))
    if not todo:
        print("没有待做项")
        return 0

    from mlx_lm import generate, load

    t0 = time.time()
    model, tok = load(MODEL)
    print("模型加载 %.1fs" % (time.time() - t0))

    for i, r in enumerate(todo, 1):
        prompt = PROMPT.format(src=r["body"])
        msgs = [{"role": "user", "content": prompt}]
        try:
            text = tok.apply_chat_template(
                msgs, add_generation_prompt=True, tokenize=False, enable_thinking=False)
        except TypeError:
            text = tok.apply_chat_template(
                msgs, add_generation_prompt=True, tokenize=False)
        t1 = time.time()
        out = generate(model, tok, prompt=text, max_tokens=96, verbose=False).strip()
        # 去掉模型偶尔加的引号或「改写：」前缀
        out = out.lstrip("改写：: ").strip().strip('"').strip()
        done[r["id"]] = {
            "id": r["id"], "src": r["body"], "rewrite": out,
            "verified": False, "gen_s": round(time.time() - t1, 1),
        }
        print("[%d/%d] %.1fs  %s" % (i, len(todo), time.time() - t1, out[:60]))
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(
            {"items": list(done.values())}, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n累计 %d 条，总耗时 %.0fs，已写 %s" % (len(done), time.time() - t0, OUT))
    print("注意：全部标 verified=False，抽样核过才能当正例。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())