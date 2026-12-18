"""Agent Card 注册表。

## 输入 / 输出槽位
- 卡片目录：``AGENT_CARDS_DIR = ~/.liquid/agent_cards``；注册 / 查询 :class:`AgentCard`。

## 现行判定条件
- 卡片字段含 name、description、version 等；注册表负责本地持久化与检索。

## 历史与边界依据
- 蒸馏 Marvis a2a_cards/，LC_457 破甲落地。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

AGENT_CARDS_DIR = Path.home() / ".liquid" / "agent_cards"


@dataclass
class AgentCard:
    """Agent 卡片元数据记录：名称、描述、版本、协议绑定、能力与技能清单。"""
    name: str = ""
    description: str = ""
    version: str = "0.1.0"
    url: str = ""
    protocol_binding: str = "JSONRPC"
    protocol_version: str = "1.0"
    capabilities_streaming: bool = True
    capabilities_push: bool = False
    skills: list = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    # ── 第二波蒸馏 (LC_458 A1): 检索模式声明 ──
    retrieval_modes: list[str] = field(default_factory=lambda: ["memory_only"])
    """本 agent 支持的检索模式 (memory_only / raw_history / merged_rerank)。
    merged_rerank = memory + raw_history 双通道合并 rerank (SourceRAGBridge 模式)。
    """

    @classmethod
    def from_dict(cls, d: dict) -> "AgentCard":
        iface = (d.get("supportedInterfaces") or [{}])[0]
        caps = d.get("capabilities", {})
        return cls(
            name=d.get("name", ""),
            description=d.get("description", ""),
            version=d.get("version", "0.1.0"),
            url=iface.get("url", ""),
            protocol_binding=iface.get("protocolBinding", "JSONRPC"),
            protocol_version=iface.get("protocolVersion", "1.0"),
            capabilities_streaming=caps.get("streaming", True),
            capabilities_push=caps.get("pushNotifications", False),
            skills=d.get("skills", []),
            metadata={k: v for k, v in d.items()
                      if k not in ("name", "description", "version",
                                  "supportedInterfaces", "capabilities", "skills")},
        )

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "supportedInterfaces": [{
                "url": self.url,
                "protocolBinding": self.protocol_binding,
                "protocolVersion": self.protocol_version,
            }],
            "capabilities": {
                "streaming": self.capabilities_streaming,
                "pushNotifications": self.capabilities_push,
            },
            "skills": self.skills,
            **self.metadata,
        }


class AgentCardRegistry:
    """Agent 卡片注册表：按目录读写卡片文件。"""
    def __init__(self, root: Optional[Path] = None):
        self.root = root or AGENT_CARDS_DIR
        self._cache: dict[str, tuple[float, AgentCard]] = {}

    def _ensure_dir(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    def list_cards(self) -> list[AgentCard]:
        self._ensure_dir()
        cards: list[AgentCard] = []
        for p in sorted(self.root.glob("*.json")):
            try:
                mtime = p.stat().st_mtime
                if p.name in self._cache:
                    cache_mtime, card = self._cache[p.name]
                    if cache_mtime == mtime and (time.time() - mtime) < 900:
                        cards.append(card)
                        continue
                data = json.loads(p.read_text(encoding="utf-8"))
                card = AgentCard.from_dict(data)
                self._cache[p.name] = (mtime, card)
                cards.append(card)
            except (json.JSONDecodeError, OSError):
                continue
        return cards

    def get(self, name: str) -> Optional[AgentCard]:
        for c in self.list_cards():
            if c.name == name:
                return c
        return None

    def install(self, card: AgentCard) -> Path:
        self._ensure_dir()
        fp = self.root / f"{card.name}.json"
        fp.write_text(json.dumps(card.to_dict(), ensure_ascii=False, indent=2),
                     encoding="utf-8")
        self._cache[f"{card.name}.json"] = (fp.stat().st_mtime, card)
        return fp

    def remove(self, name: str) -> bool:
        fp = self.root / f"{name}.json"
        if fp.exists():
            fp.unlink()
            self._cache.pop(f"{name}.json", None)
            return True
        return False

    def summary(self) -> dict:
        cards = self.list_cards()
        c: dict[str, int] = {}
        for x in cards:
            c[x.protocol_binding] = c.get(x.protocol_binding, 0) + 1
        return {
            "total": len(cards),
            "by_protocol": c,
            "agents": [{"name": c.name, "url": c.url, "binding": c.protocol_binding,
                        "skills": len(c.skills)} for c in cards],
        }


MARVIS_PPT_CARD = AgentCard(
    name="ppt-generation-agent",
    description="面向办公场景的演示文稿生成 Agent (参考 Marvis A2A Card)",
    version="0.1.0",
    url="https://example.com/marvis-vedas-ppt/rpc",
    protocol_binding="JSONRPC",
    protocol_version="1.0",
    capabilities_streaming=True,
    skills=[
        {"id": "ppt-generate-from-topic", "name": "主题生成 PPT"},
        {"id": "ppt-generate-from-materials", "name": "基于素材生成 PPT"},
    ],
    retrieval_modes=["memory_only", "raw_history", "merged_rerank"],
)
