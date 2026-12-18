"""长会话 / 长上下文提取式压缩：选行保留，非生成式摘要。

## 输入 / 输出槽位
- 输入：上下文文本与 token 计数；输出压缩后文本；no-gain / 异常场景保留原文。

## 现行判定条件
- 超阈值触发选行保留；单条 < MIN_CANDIDATE_TOKENS 绝不触碰；压后 ≥ 压前则保留原文（no-gain 保护）；任何异常保留原文（fail-open）；压缩仅裁剪噪声行，决策 / 错误 / 文件路径 / 代码 / 结论等语义结构保留。
- 触发阈值：环境变量 LIQUID_CONTEXT_COMPRESS_TOKENS（默认 0 = 不压缩），与 LIQUID_EVIDENCE_BUDGET 运维风格一致；底层 storage 完整存档，蒸馏与归档互不干扰。

## 历史与边界依据
- 蒸馏 Octomind condense.rs，落地液环；契合零向量、确定性、零丢失哲学。
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path


def estimate_tokens(text: str) -> int:
    """字符数 / 4 启发式（对预算触发判断足够精确，零依赖 tiktoken）。"""
    if not text:
        return 0
    return max(1, len(text) // 4)


# 高价值行信号：保留含错误/决策/文件路径/代码定义/符号的行
_HIGH_VALUE = re.compile(
    r"(?i)("
    r"\b(error|failed|exception|traceback|panic)\b"  # 错误/异常
    r"|\b(decision|changed|fixed|result|todo|fix|note)\b"  # 决策/结论
    r"|[\w./\-]+\.(py|rs|ts|js|go|toml|json|md|yaml|yml)"  # 文件路径
    r"|^\s*(def|fn|func|class|impl|pub|import|export)\b"  # 代码定义
    r"|=>|==|!=|::|->"  # 代码符号
    r")"
)
# 噪声行信号：空/纯符号行、闲聊开场
_NOISE = re.compile(
    r"(?i)^[\s>*\-–·•]*$"
    r"|^(thinking|let me|i'll|sure|okay|great|here's)\b"
)


@dataclass
class CondenseReport:
    """压缩运行报告（对齐原版统计字段）。"""

    triggered: bool = False
    candidates: int = 0
    condensed: int = 0
    untouched: int = 0
    saved_tokens: int = 0
    notes: list = field(default_factory=list)
    archive_handle: str | None = None
    archive_dropped: int = 0


# fast-jev-compaction 蒸馏：调用信息行识别（命令/路径/参数比大段输出更需保留）
_CALL_INFO = re.compile(
    r"(?i)^[\s>*\-]*("
    r"\$ |\$ |python3? |pip |npm |git |curl |brew |cd |ls |cat |grep |"
    r"[\w./\-]+\.(py|rs|ts|js|go|toml|json|md|yaml|yml)\b"
    r"|def |fn |func |class |import |export "
    r"|=>|==|!=|::|->"
    r")"
)
# 大段输出行特征：长行、无命令前缀、纯数据/日志
_OUTPUT_LINE = re.compile(r"^[\s]*[\d\s\.\-:|]+$|^[\s]*\{.*\}$|^[\s]*\[.*\]$")


class ExtractiveCondenser:
    """超阈值触发 → 选行保留（非生成式摘要）→ fail-open 不崩。

    与原版 condense_round 不变量对齐：
      - 整轮 token 总和 > threshold 才触发（防小结果免费注入大轮）
      - 单条 < MIN_CANDIDATE_TOKENS 绝不触碰
      - 压后 ≥ 压前则保留原文 (no-gain)
      - 任何异常返回原样 (fail-open)

    fast-jev-compaction 蒸馏增强（2026-09-25）：
      - 保护窗口：最近 protect_last_n 条结果无条件保留
      - 双维度打分：调用信息行（命令/路径/参数）权重高于输出行
      - 中间档 drop_result：保留调用信息+截断输出详情，非全删
    """

    MIN_CANDIDATE_TOKENS = 512
    KEEP_RATIO = 0.5  # 候选结果最多保留的行比例上限
    PROTECT_LAST_N = 6  # 保护窗口：最近6条无条件保留（fast-jev默认值）
    DROP_RESULT_TRUNCATE = 3  # 中间档：输出详情保留前N行

    def __init__(self, tokens_threshold: int = 0, protect_last_n: int = None,
                 archive_dir: str | Path | None = None):
        # 0 = 不压缩（缺省关闭，与 LIQUID_EVIDENCE_BUDGET 风格一致）
        self.tokens_threshold = tokens_threshold
        self.protect_last_n = protect_last_n if protect_last_n is not None else self.PROTECT_LAST_N
        # 冷档案目录：None = 不写 sidecar（保持旧行为）；传入后被裁下行落盘并返回句柄
        self.archive_dir = Path(archive_dir) if archive_dir else None

    def _write_archive(self, dropped_groups: list[list[str]], rep: CondenseReport) -> None:
        """把被裁下行写入 sidecar 冷档案；失败仅记 note，不阻断压缩（fail-open）。"""
        if not self.archive_dir or not dropped_groups:
            return
        try:
            self.archive_dir.mkdir(parents=True, exist_ok=True)
            handle = "archive-%d.json" % int(time.time() * 1000)
            payload = {
                "id": handle,
                "created": time.time(),
                "dropped": [line for group in dropped_groups for line in group],
            }
            (self.archive_dir / handle).write_text(
                json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            rep.archive_handle = handle
            rep.archive_dropped = len(payload["dropped"])
        except Exception as e:  # 冷档案失败不影响主线压缩结果
            rep.notes.append("fail-open archive: %s" % e)

    def _is_call_info(self, line: str) -> bool:
        """识别调用信息行（命令/路径/参数/代码定义），这类行长期价值更高。"""
        return bool(_CALL_INFO.search(line))

    def _information_content(self, line: str) -> float:
        """MDL/交叉熵思想：行的信息内容近似（d798 3Blue1Brown蒸馏）。

        信息内容 = -log2(p)，稀有模式信息含量高。
        用字符级独特性近似：独特字符比例越高，信息内容越大，越应保留。
        零依赖、确定性、与 _score_line 同量级。
        """
        stripped = line.strip()
        if len(stripped) < 3:
            return 0.0
        unique_chars = len(set(stripped))
        diversity = unique_chars / max(1, len(stripped))
        return diversity * min(2.0, len(stripped) / 40.0)

    def _score_line(self, line: str) -> float:
        """启发式重要性打分（三维度：调用信息+输出详情+信息内容，零 LLM 依赖）。

        fast-jev-compaction 蒸馏：keepCall 与 keepResult 解耦——
        调用信息行（命令/路径/参数）额外加权，因为比大段输出更需长期保留。

        d798 交叉熵蒸馏：信息内容（MDL）作为第三维度——
        稀有/高多样性行信息含量高（-log2(p)大），优先保留。
        """
        s = 0.0
        if _HIGH_VALUE.search(line):
            s += 3.0
        if _NOISE.search(line):
            s -= 2.0
        stripped = line.strip()
        if len(stripped) >= 20:
            s += 1.0
        if self._is_call_info(line):
            s += 2.5
        s += self._information_content(line)
        if len(stripped) > 40 and stripped.count(stripped[:10]) > 2:
            s -= 1.5
        return s

    def _drop_result_truncate(self, lines: list) -> tuple[str, list[str]]:
        """中间档 drop_result：保留调用信息行 + 输出详情前N行（fast-jev蒸馏）。

        适用于：调用信息需保留，但大段输出详情可截断。
        不是全删（drop_call），也不是全保留（keep），是中间态。
        返回 (压缩后文本, 被截断的输出行)；尾部行供冷档案归档。
        """
        call_lines = [ln for ln in lines if self._is_call_info(ln)]
        output_lines = [ln for ln in lines if not self._is_call_info(ln)]
        dropped = output_lines[self.DROP_RESULT_TRUNCATE:]
        truncated = output_lines[:self.DROP_RESULT_TRUNCATE]
        if dropped:
            truncated.append(f"... [truncated {len(dropped)} output lines]")
        return "\n".join(call_lines + truncated), dropped

    def condense_round(self, results: list) -> tuple:
        """results: list of dict {"tool": str, "content": str}

        返回 (压缩后 results, CondenseReport)。fail-open 时 triggered=False。

        fast-jev-compaction 蒸馏增强：
        - 保护窗口：最近 protect_last_n 条结果无条件保留（防当前任务上下文丢失）
        - 三分法：keep（全保留）/ drop_result（保留调用+截断输出）/ drop_call（行级压缩）
        """
        rep = CondenseReport()
        try:
            sizes = [estimate_tokens(r.get("content", "")) for r in results]
            if sum(sizes) <= self.tokens_threshold:
                return results, rep  # 未触发
            rep.triggered = True

            # 保护窗口：最近 N 条结果无条件保留（fast-jev protect range）
            # 仅当结果数 > 保护数时才启用，否则少量结果全部被保护导致无候选可压缩
            total = len(results)
            if self.protect_last_n > 0 and total > self.protect_last_n:
                protect_start = total - self.protect_last_n
            else:
                protect_start = total

            candidates = [i for i, t in enumerate(sizes)
                          if t >= self.MIN_CANDIDATE_TOKENS and i < protect_start]
            rep.candidates = len(candidates)
            if not candidates:
                return results, rep

            out = list(results)
            archive_dropped: list[list[str]] = []
            for idx in candidates:
                r = results[idx]
                original = r.get("content", "")
                before = estimate_tokens(original)
                lines = original.splitlines()
                if len(lines) <= 2:
                    rep.untouched += 1
                    continue

                # 双维度打分：调用信息行权重更高
                scored = [(self._score_line(ln), i, ln) for i, ln in enumerate(lines)]
                scored.sort(key=lambda x: x[0], reverse=True)
                keep_n = max(2, int(len(lines) * self.KEEP_RATIO))
                keep_idx = sorted(i for _, i, _ in scored[:keep_n])

                # 三分法决策：
                # - 如果高分行主要是调用信息，用 drop_result 中间档（保留调用+截断输出）
                # - 否则用标准行级压缩（drop_call 风格）
                high_score_lines = [ln for _, _, ln in scored[:keep_n]]
                call_ratio = sum(1 for ln in high_score_lines if self._is_call_info(ln)) / max(1, len(high_score_lines))

                if call_ratio >= 0.4 and len(lines) > 10:
                    # 中间档 drop_result：保留调用信息 + 截断输出详情
                    new_content, dropped_output = self._drop_result_truncate(lines)
                    after = estimate_tokens(new_content)
                    if after >= before:
                        rep.untouched += 1
                        continue
                    archive_dropped.append(dropped_output)
                    out[idx] = {"tool": r.get("tool", ""), "content": new_content}
                    rep.condensed += 1
                    rep.saved_tokens += (before - after)
                else:
                    # 标准行级压缩（drop_call 风格：只保留高分行）
                    new_content = "\n".join(lines[i] for i in keep_idx)
                    after = estimate_tokens(new_content)
                    if after >= before:  # no-gain 保护
                        rep.untouched += 1
                        continue
                    archive_dropped.append([lines[i] for i in range(len(lines)) if i not in keep_idx])
                    out[idx] = {"tool": r.get("tool", ""), "content": new_content}
                    rep.condensed += 1
                    rep.saved_tokens += (before - after)

            self._write_archive(archive_dropped, rep)
            if rep.condensed:
                rep.notes.append("📎 CONDENSED by supervisor (fast-jev: protect+dual-score+drop_result)")
            return out, rep
        except Exception as e:
            rep.notes.append(f"fail-open: {e}")
            return results, rep


def compress_context(
    texts: list,
    threshold: int | None = None,
    archive_dir: str | Path | None = None,
) -> tuple:
    """液环便捷入口：把多条证据/上下文作为一轮压缩。

    texts: 待压缩文本列表（如 recall 返回的多条证据 content）
    threshold: 触发阈值 token；None 时读 LIQUID_CONTEXT_COMPRESS_TOKENS（默认 0=不压）
    archive_dir: 冷档案目录；None = 不写 sidecar（旧行为）
    返回 (压缩后文本列表, CondenseReport)
    """
    if threshold is None:
        threshold = int(os.environ.get("LIQUID_CONTEXT_COMPRESS_TOKENS", "0"))
    if threshold <= 0:
        return list(texts), CondenseReport()  # 未启用
    results = [{"tool": "", "content": t} for t in texts]
    out, rep = ExtractiveCondenser(threshold, archive_dir=archive_dir).condense_round(results)
    return [r["content"] for r in out], rep


# ---------------------------------------------------------------------------
# RE-TRAC 同构：结构化三组分笔记（提取式分桶，非生成式）
# 把压缩后的证据/上下文按语义分桶为 {answer, evidence, open}，
# 对应 RE-TRAC 的「当前最优答案 + 证据库 + 不确定项/待探索」。
# 零 LLM 依赖、fail-open，契合液环「提取式、确定性、零丢失」哲学。
# ---------------------------------------------------------------------------
_BUCKET_ANSWER = re.compile(
    r"(?i)("
    r"\b(result|fixed|changed|decision|conclusion|answer|resolved|done)\b"
    r"|结论|已修复|决定|已解决"
    r")"
)
_BUCKET_OPEN = re.compile(
    r"(?i)("
    r"\b(failed|exception|error|uncertain|unknown|pending|todo|wip)\b"
    r"|待探索|待定|不确定|失败|待办|未解决"
    r")"
)
_BUCKET_EVIDENCE = re.compile(
    r"(?i)("
    r"[\w./\-]+\.(py|rs|ts|js|go|toml|json|md|yaml|yml)"  # 文件路径
    r"|=>|==|!=|::|->"  # 代码符号
    r"|\b(path|evidence|data|source|依据|来源|数据)\b"
    r")"
)


def structured_note(
    texts: list,
    threshold: int | None = None,
) -> dict:
    """RE-TRAC 同构：把多条证据/上下文压成结构化三组分笔记。

    返回 {answer, evidence, open} 三个文本列表。分桶为提取式
    （按行语义正则归类），不生成新内容，fail-open（异常返回空桶）。

    - answer   : 当前最优结论 / 已修复 / 决策
    - evidence : 路径 / 符号 / 数据 / 来源等支撑性内容（保底桶，不丢行）
    - open     : 失败 / 异常 / 不确定 / 待探索项
    """
    try:
        compressed, _ = compress_context(texts, threshold)
        buckets = {"answer": [], "evidence": [], "open": []}
        for t in compressed:
            for line in t.splitlines():
                s = line.strip()
                if not s:
                    continue
                if _BUCKET_OPEN.search(s):
                    buckets["open"].append(s)
                elif _BUCKET_ANSWER.search(s):
                    buckets["answer"].append(s)
                else:
                    buckets["evidence"].append(s)  # 保底不丢
        return buckets
    except Exception:
        return {"answer": [], "evidence": [], "open": []}
