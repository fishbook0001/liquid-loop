"""记忆治理三层分离模块（LC-20261105-25 落地）

来源：ChatGPT 越用越省事调研——聊天记录 ≠ 工作经验
核心洞察：记忆不是存储问题，是治理问题——三层分离

三层：
  L1 长期记忆（long_term）：跨会话偏好/知识/规则
  L2 会话历史（session_history）：完整消息流
  L3 会话状态（session_state）：当前任务变量和进度

设计原则：
  - 读取分离：recall 走 L1，上下文窗口走 L2，任务执行走 L3
  - 写入分离：L1 蒸馏（低频），L2 实时（高频），L3 任务驱动
  - 生命周期分离：L1 持久，L2 会话结束即归档，L3 任务结束即清理
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class MemoryGovernance:
    """记忆治理三层分离"""
    long_term: Dict[str, any] = field(default_factory=dict)
    session_history: List[Dict] = field(default_factory=list)
    session_state: Dict[str, any] = field(default_factory=dict)

    def write_long_term(self, key: str, value: any, principal: Optional[str] = None,
                        scope: Optional[str] = None, expires: Optional[float] = None) -> dict:
        """写长期记忆（蒸馏后的知识/规则）。

        2026-12-06 按 arXiv:2611.07554《The Memory Trap》补授权范围：
        写入前过 `guard_write`，level≥3 的许可型记忆缺 principal 或非 explicit 直接拒写
        （ScopeEscalation），并把 scope_level / principal / expires 一起落盘，供召回方判断
        「这条还适用吗」。老调用方（只传 key/value）在普通知识下行为不变。
        """
        from .memory_scope import guard_write

        text = f"{key} {value}"
        audit = guard_write(text, principal=principal, scope=scope)
        entry = {
            "value": value,
            "type": "long_term",
            "scope_level": audit.level,
            "scope_reasons": audit.reasons,
            "principal": principal,
            "scope": scope or "task",
            "expires": expires,
            "written_at": time.time(),
        }
        self.long_term[key] = entry
        return entry

    def write_session_history(self, message: Dict) -> None:
        """写会话历史（原始消息）"""
        self.session_history.append({
            "message": message,
            "type": "session_history",
        })

    def write_session_state(self, key: str, value: any) -> None:
        """写会话状态（当前任务变量）"""
        self.session_state[key] = {
            "value": value,
            "type": "session_state",
        }

    def recall_long_term(self, query: str) -> List[Dict]:
        """读长期记忆（跨会话召回）"""
        # 精确/子串匹配，禁向量（守液环禁向量铁律）
        results = []
        for key, item in self.long_term.items():
            if query.lower() in key.lower() or key.lower() in query.lower():
                results.append({"key": key, **item})
        return results

    def get_session_context(self, last_n: int = 10) -> List[Dict]:
        """读会话历史（最近 N 条）"""
        return self.session_history[-last_n:]

    def get_task_state(self, key: str) -> Optional[any]:
        """读会话状态（任务变量）"""
        item = self.session_state.get(key)
        return item["value"] if item else None

    def clear_session(self) -> None:
        """清理会话（L2/L3 清空，L1 保留）"""
        self.session_history.clear()
        self.session_state.clear()

    def stats(self) -> Dict:
        """三层统计"""
        return {
            "long_term_count": len(self.long_term),
            "session_history_count": len(self.session_history),
            "session_state_keys": list(self.session_state.keys()),
        }


# 全局单例
_governance = MemoryGovernance()


def get_governance() -> MemoryGovernance:
    return _governance
