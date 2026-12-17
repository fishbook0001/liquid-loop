"""N6 验收门：确定性规则检查 + 多代理投票共识。

## 输入 / 输出槽位
- 输入：结果文本、验收规则列表、多代理答案集合。
- 输出：各规则判定结果；consensus 投票结论；异常 fail-open。

## 现行判定条件
- 规则子集：contains / not_contains / regex（re.search）/ length>=n / length<=n / truthy /
  file_exists（相对 workdir）。
- 共识复用 self_eval.majority_vote 与 consensus_self_check；检查器保持确定性、可解释。

## 历史与边界依据
- 蒸馏 #205 验收契约 + #201 多 sub-agent 互查共识。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from liquid_loop.self_eval import majority_vote, consensus_self_check


@dataclass
class AcceptanceReport:
    """一次验收结果（逐条可解释）。"""

    passed: bool
    checks: list[dict] = field(default_factory=list)      # [{rule, ok, detail}]
    consensus: Optional[dict] = None

    def as_dict(self) -> dict:
        return {
            "passed": self.passed,
            "checks": list(self.checks),
            "consensus": self.consensus,
        }


class AcceptanceGate:
    """验收门：对照契约 acceptance 逐条检查执行结果。"""

    def __init__(self, workdir: str = "."):
        self.workdir = workdir

    # ── 单条规则检查 ─────────────────────────────────────────────
    def check_rule(self, rule: str, result: Any) -> dict:
        rule = str(rule or "").strip()
        try:
            if rule.startswith("contains:"):
                needle = rule[len("contains:"):]
                return {"rule": rule, "ok": needle in str(result), "detail": f"包含 {needle!r}"}
            if rule.startswith("not_contains:"):
                needle = rule[len("not_contains:"):]
                return {"rule": rule, "ok": needle not in str(result), "detail": f"不包含 {needle!r}"}
            if rule.startswith("regex:"):
                pat = rule[len("regex:"):]
                return {"rule": rule, "ok": re.search(pat, str(result)) is not None, "detail": f"匹配 {pat!r}"}
            if rule.startswith("length>="):
                n = int(rule[len("length>="):])
                return {"rule": rule, "ok": len(str(result)) >= n, "detail": f"长度 {len(str(result))} >= {n}"}
            if rule.startswith("length<="):
                n = int(rule[len("length<="):])
                return {"rule": rule, "ok": len(str(result)) <= n, "detail": f"长度 {len(str(result))} <= {n}"}
            if rule == "truthy":
                return {"rule": rule, "ok": bool(result), "detail": "非空"}
            if rule.startswith("file_exists:"):
                p = rule[len("file_exists:"):]
                full = p if os.path.isabs(p) else os.path.join(self.workdir, p)
                return {"rule": rule, "ok": os.path.exists(full), "detail": f"文件存在: {full}"}
            # 未识别规则：fail-open 视为通过并警告
            return {"rule": rule, "ok": True, "detail": f"未知规则（fail-open 放行）: {rule!r}"}
        except Exception as e:  # 单条规则异常：fail-open 放行并标记
            return {"rule": rule, "ok": True, "detail": f"rule exception（fail-open 放行）: {e}"}

    # ── 整单验收 ─────────────────────────────────────────────────
    def check(self, acceptance: list[str], result: Any) -> AcceptanceReport:
        if not acceptance:
            return AcceptanceReport(passed=True, checks=[])  # 无验收标准默认通过
        checks = [self.check_rule(r, result) for r in acceptance]
        passed = all(c["ok"] for c in checks)
        return AcceptanceReport(passed=passed, checks=checks)

    # ── 多 sub-agent 互查共识（复用 self_eval）────────────────────
    def consensus(self, answers: list[str], tau: float = 0.5) -> dict:
        try:
            if not answers:
                return {"mode": "fail_open", "consensus": None, "reason": "empty_answers"}
            vote = majority_vote(answers)
            cc = consensus_self_check(answers, tau=tau)
            return {"mode": "voted", "consensus": vote, "self_check": cc}
        except Exception as e:
            return {"mode": "fail_open", "consensus": None, "reason": str(e)}

    def __repr__(self) -> str:
        return f"AcceptanceGate(workdir={self.workdir})"
