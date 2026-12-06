"""identity.py — 液环的 agent 身份原语。

规则（2026-12-06 定）：任何 agent 调用写侧入口都必须带身份 id。
没有身份 id 的写入不是「匿名写入」，而是不可归属的污染，直接拒绝。

用法：
    from liquid_loop.identity import require_agent_id
    who = require_agent_id(caller, where="publish_plan")

约定：
    - 身份 id 只允许小写字母数字与 . _ : -，长度 2~64，首字符非符号；
    - "anonymous" / "unknown" / "none" / "system" 等占位值不算身份；
    - 库内不读环境变量做兜底，身份只能由调用方显式传入；
      CLI 负责把 --agent / $LL_AGENT_ID 解析成显式参数。
"""
from __future__ import annotations

import os
import re

AGENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._:-]{1,63}$")
RESERVED = frozenset({"anonymous", "unknown", "none", "null", "na", "system", "default"})
ENV_KEYS = ("LL_AGENT_ID", "JUNSHI_CALLER")


class MissingAgentId(ValueError):
    """缺少身份 id 或身份 id 非法。"""


def normalize(value) -> str:
    return str(value or "").strip().lower()


def require_agent_id(value, where: str = "") -> str:
    agent_id = normalize(value)
    at = (" @%s" % where) if where else ""
    if not agent_id:
        raise MissingAgentId("agent_id required%s：调用方必须显式带身份" % at)
    if agent_id in RESERVED:
        raise MissingAgentId("agent_id reserved%s：%r 不是有效身份" % (at, agent_id))
    if not AGENT_ID_RE.match(agent_id):
        raise MissingAgentId(
            "agent_id invalid%s：%r（允许小写字母数字与 . _ : -，2~64 位）" % (at, agent_id)
        )
    return agent_id


def agent_id_from_env() -> str:
    """仅 CLI 层使用；库内不调用，避免进程环境串身份。"""
    for key in ENV_KEYS:
        v = normalize(os.environ.get(key))
        if v:
            return v
    return ""


def resolve_cli(explicit=None, where: str = "cli") -> str:
    return require_agent_id(explicit or agent_id_from_env(), where=where)
