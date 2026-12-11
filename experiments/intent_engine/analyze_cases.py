"""用 analyze() 端到端跑 18 个 case，验证接入语义判据后不再误覆写。"""

from __future__ import annotations

import json
from pathlib import Path

from liquid_loop.intent.analysis import Act, analyze
from liquid_loop.intent.cognition import Candidate

CASES = Path("/Volumes/Fishbook/液环/liquidloop-core/experiments/rule_supersession/cases.json")


def main():
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    ok = 0
    for c in cases:
        if c.get("new_key"):
            new = next(e["content"] for e in c["entries"] if e["key"] == c["new_key"])
            # 真实场景里新句尚未入库，候选里不能含它自己
            cands = [Candidate(e["key"], e["content"]) for e in c["entries"] if e["key"] != c["new_key"]]
        else:
            new = c["write_probe"]["content"]
            cands = [Candidate(e["key"], e["content"]) for e in c["entries"]]

        f = analyze(new, cands)
        want_sup = c["mode"] == "supersede"
        got_sup = f.act is Act.SUPERSEDE
        good = want_sup == got_sup
        ok += good
        print(f"{'✓' if good else '✗'} {c['id']:4s} {c['mode']:11s} → {f.act.value:9s} "
              f"score={f.score:.3f} target={f.target or '-'}")

    print(f"\n{ok}/{len(cases)} 动作判定正确")


if __name__ == "__main__":
    main()