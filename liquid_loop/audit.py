"""轻量级审计链：每次变更追加 SHA256 链式哈希。

## 输入 / 输出槽位
- 输入：变更条目；输出链式哈希审计记录。

## 现行判定条件
- 每条变更追加到审计链，哈希沿前一条链接形成可校验链。

## 历史与边界依据
- 审计原语；供 approval_ledger、junshi_landing 等模块复用。
"""
from __future__ import annotations

import hashlib
import json
import os
import re

from .output_privacy import scrub_text
from .textutil import (
    now,
)

class AuditChain:
    """轻量级审计链：每次变更追加 SHA256 链式哈希"""

    def __init__(self, audit_path: str):
        self._path = audit_path
        self._chain: list[str] = []
        self._load()

    def _load(self):
        if os.path.exists(self._path):
            with open(self._path) as f:
                for line in f:
                    line = line.strip()
                    if line:
                        parts = line.split("|")
                        if len(parts) >= 2:
                            self._chain.append(parts[1])

    def _maybe_rotate(self) -> None:
        """08-18 工程化修复：按大小轮转，防 audit.log 无限增长（轮转为断链点，工程取舍）。"""
        try:
            max_bytes = int(os.environ.get("LL_AUDIT_MAX_BYTES", "8388608"))  # 默认 8MB
            if os.path.exists(self._path) and os.path.getsize(self._path) > max_bytes:
                os.replace(self._path, self._path + ".1")
                self._chain = []
        except (OSError, ValueError):
            pass  # 轮转失败不影响写

    def append(self, event_type: str, data: str) -> str:
        self._maybe_rotate()
        data, _ = scrub_text(str(data))
        prev = self._chain[-1] if self._chain else "genesis"
        chain_hash = hashlib.sha256(f"{event_type}:{data}:{prev}".encode()).hexdigest()[:16]
        self._chain.append(chain_hash)
        ts = now()
        with open(self._path, "a") as f:
            f.write(f"{ts}|{chain_hash}|{event_type}|{data}|{prev}\n")
        return chain_hash

    @staticmethod
    def _reason_tokens(text: str) -> set[str]:
        text = str(text or "")
        tokens = {t.lower() for t in re.findall(r"[A-Za-z0-9\u4e00-\u9fff]+", text)}
        tokens |= {ch for ch in text if "\u4e00" <= ch <= "\u9fff"}
        return tokens

    def append_reasoning(self, context: str, action_kind: str,
                         candidates: list[str],
                         action_args: dict | None = None) -> dict:
        """动作接地理由合成：只看动作种类，不看参数，避免事后合理化。

        契约:
          in : context + action_kind + candidates；action_args 必须缺省
          out: {ok, rationale, score, audit_hash, hindsight_guard}
          edge: action_args 非空/非 None → 拒绝合成（参数可见会诱导 hindsight）。
        零 LLM：用上下文/动作种类与候选的词面重叠做确定性选择。
        """
        if action_args is not None:
            return {"ok": False, "reason": "action_args_visible",
                    "hindsight_guard": "reject_args"}
        if not isinstance(candidates, list) or not candidates:
            return {"ok": False, "reason": "no_candidates"}
        query = self._reason_tokens(f"{context} {action_kind}")
        best, best_score = "", -1.0
        for cand in candidates:
            if not isinstance(cand, str) or not cand.strip():
                continue
            score = len(query & self._reason_tokens(cand))
            if score > best_score:
                best, best_score = cand.strip(), float(score)
        if not best:
            return {"ok": False, "reason": "no_valid_candidate"}
        payload = json.dumps({
            "action_kind": action_kind,
            "rationale": best,
            "candidates": len(candidates),
            "hindsight_guard": "args_hidden",
        }, ensure_ascii=False, sort_keys=True)
        audit_hash = self.append("reasoning_synthesis", payload)
        return {"ok": True, "rationale": best, "score": best_score,
                "audit_hash": audit_hash, "hindsight_guard": "args_hidden"}

    @property
    def root(self) -> str:
        return self._chain[-1] if self._chain else "genesis"

    def verify(self, entry: str) -> bool:
        """验证某条完整日志行是否匹配链中记录"""
        if "|" not in entry:
            return False
        parts = entry.strip().split("|")
        if len(parts) < 5:
            return False
        _, stored_hash, event_type, data, prev = parts[:5]
        expected = hashlib.sha256(f"{event_type}:{data}:{prev}".encode()).hexdigest()[:16]
        return expected == stored_hash
