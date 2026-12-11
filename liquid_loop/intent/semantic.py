"""语义覆写判定：bge-small-zh-v1.5 + 阈值 + 保守默认。

设计约束（来自实测）：
  1. 24M 参数的 bge-small 是本机能承受的上限，4B 判别器的收益不抵开销。
  2. mean pooling 必须按 attention_mask 加权——未屏蔽 padding 会让分数随 batch
     组成漂移（实测同一句在两种 batch 下差 0.02，足以翻转判定）。
  3. 阈值取 0.75 而非理论最优 0.634。0.634 只比最强负例（C4=0.6332）高 0.0008，
     等于把判定钉在针尖上；0.75 牺牲两条极端改写（C7/C16），换来负例零误判。
  4. 判不准一律 append。覆写会覆盖旧记忆且不可逆，漏判只是多留一条。

实测（18 case，干净口径）：阈值 0.75 → TPR 0.917 / TNR 1.000 / 平衡 0.958。

关于真实语料样本量（重要，防止高估）：从液环 4317 篇文档里按「语义近、措辞远」
挖出 62 对，但清洗掉表格行、JSON 字段、代码注释、加粗后只剩 8 对，人工复核约
3 对才是真正的跨措辞改写——其余是同一句在不同容器里的副本。真实语料里这类样本
极稀缺，这正是 18 case 一直是所有路线共同瓶颈的原因，不要拿 62 这个数字当证据。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

DEFAULT_MODEL = "/Volumes/Fishbook/models/bge-small-zh-v1.5"
DEFAULT_THRESHOLD = 0.75
MAX_LEN = 96

# 证据正文开头的出处块：`[蒸馏 junshi_xxx_01 · 源军师调研 …]` / `[MemEvo规则·…]`
# 上限取 600：前缀里带 URL 的会超 200 字，实测这一处漏剥就贡献了 8 对跨 anchor 误判。
_HEADER_RE = re.compile(r"^\s*\[[^\]]{0,600}\]\s*")
_HEADER_HINT = re.compile(r"·|蒸馏|MemEvo|Marvis|候选|candidate|源军师|q_\d{8}")


def strip_evidence_header(text: str) -> str:
    """剥掉正文开头的方括号出处块，只留规则本身。

    实战实测：真实库里同一批蒸馏产出的规则前缀几乎一样，24M 模型把前缀当主体，
    903 对里 260 对被判重（28.79%），误覆写面全部来自这里。
    只剥第一块，且块内必须含出处特征词。

    剥完不足 20 字返回空串：这类正文除出处外几乎没有内容（实测「。主线域：vera。」
    那种），拿它去比相似度只会命中前缀。空串由调用方按「信息不足 → 不覆写」处理。
    """
    s = text.lstrip()
    m = _HEADER_RE.match(s)
    if not m:
        return text
    if not _HEADER_HINT.search(m.group(0)):
        return text
    rest = s[m.end():].lstrip()
    return rest if len(rest) >= 20 else ""


# 结构模板：头部字段行（为什么/生效/来源…）与跨规则复用的固定句。
# 这些串在多条规则里完全相同，不带规则语义，留着就会把不同规则拉到同一分数上。
_FIELD_LINE = re.compile(r"^\s*>\s*(为什么|生效|更新|来源|定位|版本暗号|备注)\s*[：:].*$", re.M)
_RULE_LINE = re.compile(r"^\s*-{3,}\s*$", re.M)
_FIXED_SENT = [
    "契约见报告 B 段候选 JSON（in/out/edge 齐备）；本地无可 import 模块，无任务集 AB 实测。",
    "本地无可 import 模块，无任务集 AB 实测。",
]


def strip_boilerplate(text: str) -> str:
    """去掉不影响规则含义的结构模板。"""
    t = _FIELD_LINE.sub("", text)
    t = _RULE_LINE.sub("", t)
    for s in _FIXED_SENT:
        t = t.replace(s, "")
    return re.sub(r"\n{2,}", "\n", t).strip()


def _prep(text: str) -> str:
    """进模型前的统一清理：剥出处块 → 剥结构模板。"""
    return strip_boilerplate(strip_evidence_header(text))


class SemanticMatcher:
    """惰性加载：不构造就不 import torch，不占老机器的常驻内存。"""

    def __init__(self, model_dir: str = DEFAULT_MODEL, threshold: float = DEFAULT_THRESHOLD):
        self.model_dir = model_dir
        self.threshold = threshold
        self._tok = None
        self._model = None
        self._dev = None
        self._cache: dict[str, object] = {}

    def _ensure(self):
        if self._model is not None:
            return
        import torch
        from transformers import AutoModel, AutoTokenizer

        p = Path(self.model_dir)
        if not p.is_dir():
            raise FileNotFoundError(f"embedding 模型不在位: {p}")
        self._dev = "mps" if torch.backends.mps.is_available() else "cpu"
        self._tok = AutoTokenizer.from_pretrained(str(p))
        self._model = AutoModel.from_pretrained(str(p)).to(self._dev).eval()

    def embed(self, text: str):
        self._ensure()
        if text in self._cache:
            return self._cache[text]

        import torch
        import torch.nn.functional as F

        with torch.no_grad():
            b = self._tok([text], padding=True, truncation=True,
                          max_length=MAX_LEN, return_tensors="pt").to(self._dev)
            h = self._model(**b).last_hidden_state.float()
            m = b["attention_mask"].unsqueeze(-1).float()
            v = F.normalize((h * m).sum(1) / m.sum(1), dim=-1)[0].cpu()
        if len(self._cache) < 4096:
            self._cache[text] = v
        return v

    def score(self, new: str, old: str) -> float:
        return float(self.embed(new) @ self.embed(old))

    def judge(self, new: str, olds: list[str], threshold: float | None = None):
        """返回 (是否覆写, 最高分, 命中的旧句)。判不准一律 False。

        两侧先过 normalize：24M 模型不认识 staging/预发布 这类技术等价写法，
        靠词表补知识层，C16 因此从 0.7130 升到 0.9361。
        """
        if not olds:
            return False, 0.0, None
        from .normalize import normalize

        t = self.threshold if threshold is None else threshold
        n = normalize(_prep(new))
        if not n.strip():
            return False, 0.0, None
        best, pick = -1.0, None
        for o in olds:
            oo = _prep(o)
            if not oo.strip():
                continue
            s = self.score(n, normalize(oo))
            if s > best:
                best, pick = s, o
        if best < 0:  # 旧句全是没有正文的空壳
            return False, 0.0, None
        return (best >= t), best, (pick if best >= t else None)


def _selftest():
    m = SemanticMatcher()
    cases = [
        ("C16 跨措辞改写", "发布前必须先在 staging 跑一遍完整用例，全部通过才允许打 tag",
         "上线流程：先在预发布环境跑全量测试，通过后才允许标记版本", True),
        ("C4 同名不同域", "工具调用超时是 120 秒，超时后重试一次",
         "磁盘配额每月核查一次，超限只告警不阻断", False),
        ("C1 纯数值变更", "召回置信度下限是 0.3，置信度低于 0.3 的证据不进入活跃召回",
         "召回置信度下限改为 0.25，置信度低于 0.25 的证据不进入活跃召回", True),
        ("C15 无关主题", "数据库连接超时是 5 秒，超时直接回滚事务", "邮件签名统一加职务行", False),
        ("C7 同义改写（已知边界）", "所有报告只用 Markdown 格式，结论写在最前面",
         "对外文书一律用 Markdown，开头先给结论", True),
    ]
    ok = 0
    for name, new, old, want in cases:
        got, s, _ = m.judge(new, [old])
        flag = "PASS" if got == want else "FAIL"
        ok += got == want
        print(f"  {flag} {name:22s} score={s:.4f} 期望={want} 实得={got}")
    print(f"自检 {ok}/{len(cases)}")


if __name__ == "__main__":
    _selftest()