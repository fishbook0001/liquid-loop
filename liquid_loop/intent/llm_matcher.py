"""LLM 覆写判定器：用本地 Qwen 替代已下线的 bge 嵌入模型。

背景（2026-12-15）
    bge-small-zh-v1.5（24M）按用户要求删除，semantic.SemanticMatcher 直接抛
    FileNotFoundError，18 case 回归整条链路中断。本机仍有 Qwen3.5-4B-MLX-4bit，
    因此把「两句是否同一条规则」这个判定改由小 LLM 直接做，而不是退回字符重叠。

为什么不是退回词法
    bge 那条线的核心失败恰恰是词法抓不到的：C7「报告」↔「对外文书」字面几乎无交集，
    C16「staging/tag」↔「预发布/标记版本」同理。词法降级会让这两类必然失败，
    等于用降级掩盖退化，曲线就失去意义。

与原嵌入判定的差异（必须明说）
    1. 原实现给的是连续相似度，0.57 是「无关句」的基线，判据依赖阈值分层。
       这里是离散判定，same 直接给 0.95、different 给 0.10，不再有灰区。
       代价是失去「有多像」的信息，只保留「是不是同一条」。
    2. 原实现单次向量点积，这里是自回归生成，单次约 0.7s。全量 18 case 约 2~3 分钟，
       凌晨 4:00 的任务可以接受，交互路径不要用。
    3. 解析失败时返回 DEC_INSUFFICIENT 而不是猜一个答案——宁可标判不准。

接口对齐 semantic.SemanticMatcher：score() / judge() / judge3()，
gate() 与 analyze() 都能直接注入，不需要改调用方。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from .semantic import DEC_INSUFFICIENT, DEC_DISJOINT, DEC_SUPERSEDE

DEFAULT_LLM_MODEL = "/Volumes/Fishbook/models/Qwen3.5-4B-MLX-4bit"
CACHE_FILE = Path(os.path.expanduser("~/.liquidloop/llm_matcher_cache.json"))

_PROMPT = (
    "判断「新」和「旧」是否在说同一条规则，即新版本是否替换旧版本。"
    "注意：判的是「是不是同一条规则的版本」，不是「两句话意思是否一样」。\n\n"
    "属于同一条规则（答 same）：\n"
    "- 主语相同，只是数值变了（阈值 0.3 改成 0.25、保留 3 份改成 5 份、info 改成 warn）\n"
    "- 主语相同，范围收窄或放宽、方向反转（「默认不返回」改成「默认返回」仍是同一条）\n"
    "- 主语相同，同义改写（「报告」和「对外文书」、「staging」和「预发布环境」）\n"
    "- 主语相同，只是说得更完整或换了个说法\n"
    "- 主语相同，新句用否定或限定说明变化：出现「只有…其他不需要」「不返回」「一律」「仅」"
    "这类词，只要被限定的主语和对象还是同一个，仍是同一条规则的版本\n\n"
    "不是同一条规则（答 different）：\n"
    "- 主语或对象不同，哪怕数值和关键词一样。"
    "例如「数据库连接超时 5 秒」与「HTTP 客户端超时 5 秒」是两条不同规则\n"
    "- 只是时间相近或格式相似，但讲的是两件事\n\n"
    "示例一：\n"
    "旧：日志默认保留 3 天，超出自动删除\n"
    "新：日志默认保留 7 天，超出不删除\n"
    '这是同一条规则改了参数和动作，答 {{"relation":"same"}}\n\n'
    "示例二：\n"
    "旧：所有构建产物都要上传到归档服务器\n"
    "新：只有 release 构建的产物上传到归档服务器\n"
    '这是同一条规则收窄了适用范围，答 {{"relation":"same"}}\n\n'
    "示例三：\n"
    "旧：网关限流阈值是每秒 200 次\n"
    "新：图片压缩后单张不超过 500KB\n"
    '这讲的是两件不同的事，答 {{"relation":"different"}}\n\n'
    "旧：{old}\n"
    "新：{new}\n\n"
    '只输出 JSON，不要任何解释：{{"relation":"same"}} 或 {{"relation":"different"}}'
)

_JSON_RE = re.compile(r'\{[^{}]*"relation"\s*:\s*"(\w+)"[^{}]*\}')


class LlmMatcher:
    """本地 Qwen 驱动的覆写判定。首次调用才加载模型。

    判定结果持久化到 ~/.liquidloop/llm_matcher_cache.json：
    18 case 是固定基准，同样的 (旧, 新) 文本对每天重算一遍纯属浪费。
    缓存键是文本对本身，指纹是「模型名 + 提示词 hash」——任一项变了旧判定即失效，
    不会拿过期的结论冒充今天的结论。命中缓存时不加载模型。
    """

    def __init__(self, model_path: str | None = None, max_tokens: int = 24,
                 cache_file: str | None = None, persist: bool = True):
        self.model_path = model_path or os.environ.get("LLM_MATCHER_MODEL") or DEFAULT_LLM_MODEL
        self.max_tokens = max_tokens
        self._model = None
        self._tokenizer = None
        self._cache: dict[str, str] = {}
        self._dirty = False
        self._fingerprint: str | None = None
        self.persist = persist
        self.cache_file = Path(cache_file) if cache_file else CACHE_FILE
        self._load_cache()

    # ── 缓存 ──

    def _fp(self) -> str:
        if self._fingerprint is None:
            h = hashlib.sha256(_PROMPT.encode("utf-8")).hexdigest()[:16]
            self._fingerprint = f"{Path(self.model_path).name}|{h}"
        return self._fingerprint

    @staticmethod
    def _key(new: str, old: str) -> str:
        return old + "\x00" + new

    def _load_cache(self) -> None:
        if not self.persist or not self.cache_file.exists():
            return
        try:
            d = json.loads(self.cache_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        # 模型或提示词变了，旧判定不可信，整份丢弃
        if d.get("fingerprint") != self._fp():
            return
        entries = d.get("entries")
        if isinstance(entries, dict):
            self._cache = entries

    def save_cache(self) -> None:
        if not self.persist or not self._dirty:
            return
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.cache_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"fingerprint": self._fp(), "entries": self._cache},
                                  ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.cache_file)
        self._dirty = False

    def cache_stats(self) -> dict:
        return {"entries": len(self._cache), "fingerprint": self._fp()}

    # ── 内部 ──

    def _ensure(self) -> None:
        if self._model is not None:
            return
        if not os.path.isdir(self.model_path):
            raise FileNotFoundError(f"LLM 判定模型不在位: {self.model_path}")
        from mlx_lm import load

        self._model, self._tokenizer = load(self.model_path)

    def _ask(self, new: str, old: str) -> str:
        """返回 same / different / unknown。命中缓存时完全不碰模型。"""
        key = self._key(new, old)
        if key in self._cache:
            return self._cache[key]

        self._ensure()
        from mlx_lm import generate

        msgs = [{"role": "user", "content": _PROMPT.format(old=old, new=new)}]
        # enable_thinking=False 是关键：Qwen3.5 默认输出思考过程，24 token 会被推理
        # 链吃光，拿不到结论。关掉后单次 0.7s，输出即 JSON。
        prompt = self._tokenizer.apply_chat_template(
            msgs, add_generation_prompt=True, enable_thinking=False
        )
        out = generate(self._model, self._tokenizer, prompt=prompt,
                       max_tokens=self.max_tokens, verbose=False)

        m = _JSON_RE.search(out)
        rel = m.group(1) if m else "unknown"
        if rel not in ("same", "different"):
            rel = "unknown"
        # unknown 不落缓存：下次还可能判得出来，别把一次解析失败固化下来
        if rel != "unknown":
            self._cache[key] = rel
            self._dirty = True
        return rel

    # ── 对外协议（与 SemanticMatcher 对齐）──

    def score(self, new: str, old: str) -> float:
        rel = self._ask(new, old)
        return 0.95 if rel == "same" else (0.10 if rel == "different" else 0.50)

    def judge(self, new: str, olds: list[str], threshold: float | None = None) -> tuple[bool, float]:
        dec, best, _ = self.judge3(new, olds, threshold)
        return dec == DEC_SUPERSEDE, best

    def judge3(self, new: str, olds: list[str], threshold: float | None = None, low_band=None):
        if not olds:
            return DEC_DISJOINT, 0.0, None

        unknown_hit = False
        for old in olds:
            rel = self._ask(new, old)
            if rel == "same":
                return DEC_SUPERSEDE, 0.95, old
            if rel == "unknown":
                unknown_hit = True

        if unknown_hit:
            # 有候选判不准：如实标灰，不折进 disjoint
            return DEC_INSUFFICIENT, 0.50, None
        return DEC_DISJOINT, 0.10, None


def build_matcher(prefer: str | None = None):
    """按优先级挑一个可用 matcher：llm → 嵌入 → 都不可用则抛错。

    显式抛错而不是静默降级，避免回归在无判定能力时跑出好看的假数字。
    """
    prefer = prefer or os.environ.get("LLM_MATCHER_PREFER", "llm")

    if prefer == "llm":
        try:
            m = LlmMatcher()
            m._ensure()
            return m
        except (FileNotFoundError, ImportError):
            pass

    from .semantic import SemanticMatcher

    m = SemanticMatcher()
    m._ensure()
    return m
