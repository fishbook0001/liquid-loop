"""agent 身份原语：写侧入口必须带可归属身份 id。

## 输入 / 输出槽位
- 输入：调用方身份 id 与调用位置；``require_agent_id`` 返回校验通过的 id，非法即拒绝。

## 现行判定条件
- 格式：``^[a-z0-9][a-z0-9._:-]{1,63}$``（小写字母数字 + . _ : -，长度 2~64，首字符非符号）。
- 占位值（anonymous / unknown / none / null / na / system / default）不算身份。
- 库内不读环境变量兜底；身份只能由调用方显式传入，CLI 负责把 --agent / $LL_AGENT_ID 解析为显式参数。

## 历史与边界依据
- 规则定于 2026-12-06；无身份 id 的写入按不可归属污染直接拒绝。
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
    """归一化身份字符串：去空白并转小写。"""
    return str(value or "").strip().lower()


def require_agent_id(value, where: str = "") -> str:
    """校验 agent_id，为空抛错；where 标注调用位置。"""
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
    """解析命令行 / 环境变量中的 agent_id。"""
    return require_agent_id(explicit or agent_id_from_env(), where=where)
