"""记忆治理三层分离：按生命周期与读写路径分层。

## 输入 / 输出槽位
- 三层：L1 long_term（跨会话偏好 / 知识 / 规则）、L2 session_history（完整消息流）、
  L3 session_state（当前任务变量与进度）。

## 现行判定条件
- 读取分离：recall 走 L1，上下文窗口走 L2，任务执行走 L3。
- 写入分离：L1 蒸馏低频，L2 实时高频，L3 任务驱动。
- 生命周期分离：L1 持久，L2 会话结束归档，L3 任务结束清理。

## 历史与边界依据
- 落地编号 LC-20261105-25；核心口径：记忆是治理问题，聊天记录 ≠ 工作经验。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


class PermissionInMemory(ValueError):
    """试图把授权写进记忆。"""


@dataclass
class MemoryGovernance:
    """记忆治理三层分离"""
    long_term: Dict[str, any] = field(default_factory=dict)
    session_history: List[Dict] = field(default_factory=list)
    session_state: Dict[str, any] = field(default_factory=dict)

    def write_long_term(self, key: str, value: any) -> dict:
        """写长期记忆（只放事实与偏好，不放授权）。

        命中豁免语义直接拒收（PermissionInMemory）：授权应该当场给、当场用完，
        写进记忆就会在下个任务里变成没人生效过的通行证。任务内的临时规则
        走 `write_session_state`，会话结束自然失效。
        """
        from .guard import permission_in_memory

        hit = permission_in_memory(f"{key} {value}")
        if hit:
            raise PermissionInMemory(
                f"拒绝写入：这条是授权不是记忆（命中「{hit}」）；请当场给授权，任务内规则放 session_state")
        entry = {"value": value, "type": "long_term"}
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
    """返回全局治理实例。"""
    return _governance
