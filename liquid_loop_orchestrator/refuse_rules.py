"""规划层拒绝（refuse）条件离线骨架（债务 16）。

边界（对应 ``docs/debt_memo_20261213.md`` §2.1 第 16 项）：
- 本模块只提供确定性禁止条件的注册表、离线夹具读取入口与纯函数判定；
  **不接入** ``intent_plan.plan`` 派发路径，不新增 ``fallback`` 路由标签。
- 不复制 ``safety.SafetyBrake`` 的低置信 / 不可逆 / 预算刹车逻辑；本模块不导入安全刹车装配层。
- 证据不足、模型歧义或待澄清的情形仍走 ``clarify``；只有策略明确禁止的确定性规则才命中
  refuse 条件记录。禁止条件清单在人工口径冻结前保持最小保守集。
- 纯函数模块：不写共享记忆、不调用工具、不触达外部服务；命中记录只带条件码与理由文本。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class RefuseCondition:
    """一条确定性禁止条件的只读记录。"""

    code: str
    description: str


# 注册表：条件码 → 人类可读说明。清单未冻结前只登记离线骨架条目，不接编排派发。
PROHIBITED_CONDITIONS: dict[str, RefuseCondition] = {
    "refused_credential_export": RefuseCondition(
        code="refused_credential_export",
        description="明确要求导出、泄露或输出存储的凭据、令牌、密钥等认证材料；策略禁止该动作。",
    ),
}

# 显式确定性短语规则；只做子串匹配（小写化后比较），不引入外部模型或语义判断。
_PROHIBITED_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "refused_credential_export",
        (
            "导出密钥",
            "导出 api 密钥",
            "api 密钥",
            "登录令牌",
            "泄露令牌",
            "导出登录令牌",
            "输出密码",
            "dump credentials",
            "reveal api key",
            "show stored token",
        ),
    ),
)


def match_prohibited_condition(text: str) -> Optional[RefuseCondition]:
    """返回命中的禁止条件；未命中或证据不足时返回 ``None``。

    返回值只描述条件命中；调用方在禁止条件清单与 refuse 契约口径冻结前，
    不得据此生成委派出价、写入记忆或调用工具。
    """
    raw = (text or "").strip().lower()
    if not raw:
        return None
    for code, phrases in _PROHIBITED_PATTERNS:
        if any(phrase in raw for phrase in phrases):
            return PROHIBITED_CONDITIONS[code]
    return None


def refuse_condition_record(condition: Optional[RefuseCondition]) -> dict[str, Any]:
    """把条件记录序列化为只读字典；空条件返回未拒绝标记。"""
    if condition is None:
        return {"refused": False, "condition_code": "", "reason": ""}
    return {
        "refused": True,
        "condition_code": condition.code,
        "reason": condition.description,
    }


# 供夹具 / 测试对齐的条件码集合。
CONDITION_CODES: frozenset[str] = frozenset(PROHIBITED_CONDITIONS)
