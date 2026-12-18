"""框架-参数分离：执行逻辑与运行时配置经 ConfigPort 解耦。

## 输入 / 输出槽位
- ``FrameworkConfig`` 统一读取入口（env > cli > default）；``ConfigPort`` 抽象协议供测试注入；``describe()`` 返回参数清单。

## 现行判定条件
- 框架 = 执行逻辑（不可变、零 side effect）；参数 = 运行时配置（环境变量 / CLI flag / JSON 文件）；框架只读端口，不读全局状态；模块统一从本模块读参数，不直接 os.environ。

## 历史与边界依据
- 蒸馏 LC_459 DSH 模式 + 液环 v2.3.0 架构整理。
"""

from __future__ import annotations

import os
from dataclasses import dataclass


# ── 参数定义 schema ──────────────────────────────────────────────────────────
@dataclass
class ParamDecl:
    """参数声明：名称、类型、默认值、描述与环境变量键。"""
    name: str
    type: str                   # int | float | bool | str | path
    default: str                # 默认值字符串
    description: str
    env_key: str = ""           # 环境变量名（空=仅 CLI）


_FRAMEWORK_PARAMS: list[ParamDecl] = [
    # ── 记忆预算 ──
    ParamDecl("evidence_budget", "int", "0",
              "证据条数上限（0 不限制）", "LIQUID_EVIDENCE_BUDGET"),
    ParamDecl("context_budget", "int", "0",
              "上下文 token 预算（0 不限制）", "LIQUID_CONTEXT_BUDGET"),
    ParamDecl("context_budget_mode", "str", "merged_rerank",
              "预算模式: memory_only / raw_history / merged_rerank",
              "LIQUID_CONTEXT_BUDGET_MODE"),
    # ── 压缩 ──
    ParamDecl("compress_threshold", "int", "0",
              "触发上下文压缩的 token 阈值（0 不压缩）",
              "LIQUID_CONTEXT_COMPRESS_TOKENS"),
    # ── Memory Gate ──
    ParamDecl("faithfulness_threshold", "float", "0.7",
              "CoverageGate 覆盖率阈值（低于则拒绝写入）",
              "LIQUID_FAITHFULNESS_THRESHOLD"),
    # ── Topic Derive ──
    ParamDecl("jaccard_min", "float", "0.3",
              "主题聚类 Jaccard 相似度下限", "LIQUID_JACCARD_MIN"),
    ParamDecl("min_cluster", "int", "3",
              "主题聚类最小锚点数", "LIQUID_MIN_CLUSTER"),
    # ── Sweep ──
    ParamDecl("sweep_decay_days", "int", "30",
              "访问热度衰减半衰期（天）", "LIQUID_SWEEP_DECAY_DAYS"),
    # ── Crypto ──
    ParamDecl("age_binary", "str", "age",
              "age CLI 二进制路径", "LIQUID_AGE_BINARY"),
    # ── Sessions ──
    ParamDecl("session_ttl_hours", "int", "24",
              "会话 TTL（小时）", "LIQUID_SESSION_TTL_HOURS"),
    # ── Probe ──
    ParamDecl("probe_enabled", "bool", "true",
              "是否启用对抗样本扫描", "LIQUID_PROBE_ENABLED"),
]


# ── 读取端口 ─────────────────────────────────────────────────────────────────
class ConfigPort:
    """参数读取端口（抽象,方便测试注入）。"""

    def get(self, key: str) -> str | None:
        raise NotImplementedError

    def get_int(self, key: str, default: int = 0) -> int:
        v = self.get(key)
        if v is None:
            return default
        try:
            return int(v)
        except ValueError:
            return default

    def get_float(self, key: str, default: float = 0.0) -> float:
        v = self.get(key)
        if v is None:
            return default
        try:
            return float(v)
        except ValueError:
            return default

    def get_bool(self, key: str, default: bool = False) -> bool:
        v = self.get(key)
        if v is None:
            return default
        return v.lower() in ("1", "true", "yes", "on")


class EnvConfigPort(ConfigPort):
    """从环境变量读取（生产使用）。"""

    def get(self, key: str) -> str | None:
        return os.environ.get(key) or None


class DictConfigPort(ConfigPort):
    """从 dict 读取（测试 / CLI override 使用）。"""

    def __init__(self, data: dict[str, str]) -> None:
        self._data = data

    def get(self, key: str) -> str | None:
        return self._data.get(key)


# ── 单例入口 ─────────────────────────────────────────────────────────────────
_port: ConfigPort = EnvConfigPort()


def get_port() -> ConfigPort:
    """返回当前编排端口配置。"""
    return _port


def set_port(port: ConfigPort) -> None:
    """设置编排端口配置。"""
    global _port
    _port = port


def get(param_name: str) -> str | None:
    """读取框架参数（优先级: env > default）。"""
    decl = _INDEX.get(param_name)
    if decl is None:
        return None
    if decl.env_key:
        v = os.environ.get(decl.env_key)
        if v is not None:
            return v
    return decl.default


def get_int(name: str, default: int = 0) -> int:
    """按声明读取整型参数，缺失返回默认值。"""
    decl = _INDEX.get(name)
    if decl is None:
        return default
    raw = get(name) or str(default)
    try:
        return int(raw)
    except ValueError:
        return default


def get_float(name: str, default: float = 0.0) -> float:
    """按声明读取浮点参数，缺失返回默认值。"""
    decl = _INDEX.get(name)
    if decl is None:
        return default
    raw = get(name) or str(default)
    try:
        return float(raw)
    except ValueError:
        return default


def get_bool(name: str, default: bool = False) -> bool:
    """按声明读取布尔参数，缺失返回默认值。"""
    v = get(name)
    if v is None:
        return default
    return v.lower() in ("1", "true", "yes", "on")


def describe() -> list[dict]:
    """自文档:返回所有参数定义（供 CLI --help / docs 生成）。"""
    return [
        {"name": d.name, "type": d.type, "default": d.default,
         "description": d.description, "env_key": d.env_key}
        for d in _FRAMEWORK_PARAMS
    ]


_INDEX: dict[str, ParamDecl] = {d.name: d for d in _FRAMEWORK_PARAMS}
