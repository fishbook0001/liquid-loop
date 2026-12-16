"""离线生成意图高频锚点、因果耦合与执行场景匹配分析报告。

只读实验脚本：不回写标注集、不训练、不校准阈值、不改变生产策略。
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from liquid_loop.intent.anchor_analysis import analyze_corpus
from liquid_loop_orchestrator.intent_plan import (
    _CAPABILITY_RULES,
    _EXTERNAL_WORDS,
    _IRREVERSIBLE_WORDS,
    _POLICY,
    _REQUEST_ROUTE_MODES,
    _escalate_auth,
    _refine_capability,
)

ROOT = Path(__file__).resolve().parents[2]
LIVE_LABELS = ROOT / "experiments/intent_engine/live/intent_labels.jsonl"
SYNTHETIC_FIXTURES = ROOT / "experiments/intent_engine/audit_20261213/synthetic_intent_fixtures.jsonl"
REPORT_DIR = ROOT / "docs/intent_audit"


def load_jsonl(path: Path, source: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if "_meta" in row:
            continue
        row["source"] = source
        rows.append(row)
    return rows


def resolve_policy(row: Mapping[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    label = row["label"]
    text = row["text"]
    base_capability, base_auth, delegate_ok = _POLICY.get(label, ("general-execute", "local-write", True))
    capability = _refine_capability(text, "", base_capability)
    auth_level = _escalate_auth(text, "", base_auth)
    return {
        "capability": capability,
        "auth_level": auth_level,
        "delegate_ok": delegate_ok,
        "route_mode": _REQUEST_ROUTE_MODES.get(label, "action"),
    }


def policy_snapshot() -> dict[str, dict[str, Any]]:
    return {label: resolve_policy({"label": label, "text": ""}, {}) for label in _POLICY}


def capability_coupling(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for capability, words in _CAPABILITY_RULES:
        hits = [row for row in rows if any(word in row["text"] for word in words)]
        if not hits:
            continue
        output.append({
            "capability": capability,
            "words": list(words),
            "labels": dict(Counter(row["label"] for row in hits)),
            "rows": [row["text"] for row in hits],
        })
    return output


def auth_coupling(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    irreversible = [row for row in rows if any(word in row["text"] for word in _IRREVERSIBLE_WORDS)]
    external = [row for row in rows if any(word in row["text"] for word in _EXTERNAL_WORDS)]
    return {
        "irreversible": [{"label": row["label"], "text": row["text"]} for row in irreversible],
        "external": [{"label": row["label"], "text": row["text"]} for row in external],
    }


def md_escape(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


def anchor_table(anchors: dict[str, list[dict[str, Any]]]) -> str:
    lines = ["| 标签 | 锚点 | 类型 | 样本数 | 标签占比 | 全局占比 | Lift | 证据 |", "|---|---|---|---:|---:|---:|---:|---|"]
    for label, items in sorted(anchors.items()):
        if not items:
            continue
        for item in items[:8]:
            evidence = md_escape("；".join(item["evidence"][:2]))
            lines.append(
                f"| {md_escape(label)} | {md_escape(item['token'])} | {item['kind']} | "
                f"{item['row_count']} | {item['label_share']:.3f} | {item['global_share']:.3f} | "
                f"{item['lift']:.3f} | {evidence} |"
            )
    return "\n".join(lines)


def global_token_table(tokens: list[dict[str, Any]]) -> str:
    lines = ["| Token | 文档频次 | 标签分布 |", "|---|---:|---|"]
    for item in tokens[:20]:
        distribution = ", ".join(f"{label}:{count}" for label, count in item["label_distribution"].items())
        lines.append(f"| {md_escape(item['token'])} | {item['document_frequency']} | {md_escape(distribution)} |")
    return "\n".join(lines)


def coupling_table(edges: list[dict[str, Any]]) -> str:
    if not edges:
        return "无共享 token 边。"
    lines = ["| 标签 A | 标签 B | 共享锚点 | 共享数 | Token Jaccard |", "|---|---|---|---:|---:|"]
    for edge in edges[:20]:
        lines.append(
            f"| {md_escape(edge['label_a'])} | {md_escape(edge['label_b'])} | "
            f"{md_escape('、'.join(edge['shared_tokens'][:8]))} | {edge['shared_count']} | {edge['token_jaccard']:.3f} |"
        )
    return "\n".join(lines)


def failure_table(matches: list[dict[str, Any]]) -> str:
    failures = [match for match in matches if not match["correct"]]
    if not failures:
        return "当前离线样本无预测不一致。"
    lines = ["| 真值 | 预测 | 语句 | 最近原型 | 原型标签 | 备注 |", "|---|---|---|---|---|---|"]
    for match in failures:
        notes = "；".join(match["coupling_notes"]) or "字面原型未命中"
        lines.append(
            f"| {md_escape(match['truth_label'])} | {md_escape(match['predicted_label'])} | "
            f"{md_escape(match['text'])} | {md_escape(match['nearest_exemplar'])} | "
            f"{md_escape(match['nearest_label'])} | {md_escape(notes)} |"
        )
    return "\n".join(lines)


def chain_summary(matches: list[dict[str, Any]]) -> str:
    seen: set[str] = set()
    lines: list[str] = []
    for match in matches:
        if match["truth_label"] in seen:
            continue
        seen.add(match["truth_label"])
        policy = match["policy"]
        lines.append(
            f"- **{match['truth_label']}**：`{md_escape(match['text'])}` → 感知锚点 "
            f"{md_escape('、'.join(match['tokens'][:5]))} → 预测 `{match['predicted_label']}` → "
            f"能力 `{policy.get('capability', '')}` / 授权 `{policy.get('auth_level', '')}` / "
            f"路径 `{policy.get('route_mode', '')}` / 场景 `{match['scenario'] or '未标注'}`"
        )
    return "\n".join(lines)


def render_markdown(result: dict[str, Any], capability_hits: list[dict[str, Any]], auth_hits: dict[str, list[dict[str, Any]]]) -> str:
    metrics = result["metrics"]
    capability_lines = [
        f"- `{item['capability']}`：命中词 {', '.join(item['words'])}；标签分布 {item['labels']}"
        for item in capability_hits
    ] or ["当前样本未命中能力细化关键词。"]
    auth_lines = [
        f"- 不可逆词命中 {len(auth_hits['irreversible'])} 条；对外词命中 {len(auth_hits['external'])} 条。"
    ]
    return f"""# 意图锚点高频词、因果耦合与执行场景匹配分析（{date.today().isoformat()}）

## 1. 口径与边界

- 样本数：{result['row_count']}；标签分布：{result['label_counts']}。
- 分析对象：现有十类用户意图、字面原型 Dice、策略表、能力关键词、授权级别与粗粒度路径。
- 本报告是离线只读统计；不进入训练、校准、类别平衡、阈值标定或生产派发。
- 文中“因果链”指确定性处理链路：输入 → 感知信号 → 锚点证据 → 分类 → 策略路径；不是统计因果推断模型。

## 2. 匹配总览

- 正确：{metrics['correct']} / {result['row_count']}；离线准确率：{metrics['accuracy']:.4f}。
- 混淆矩阵：`{json.dumps(metrics['confusion'], ensure_ascii=False)}`。

## 3. 高频词总表

{global_token_table(result['global_tokens'])}

## 4. 标签锚点与 Lift

{anchor_table(result['anchors'])}

## 5. 因果链与执行场景

{chain_summary(result['matches'])}

## 6. 标签耦合

### 6.1 共享锚点边

{coupling_table(result['coupling']['label_pairs'])}

### 6.2 上下文依赖标签

{chr(10).join(f"- `{item['label']}`：承接短语 {', '.join(item['pending_phrases'])}" for item in result['coupling']['context_dependent'])}

### 6.3 能力关键词耦合

{chr(10).join(capability_lines)}

### 6.4 授权词耦合

{chr(10).join(auth_lines)}

## 7. 预测不一致样本

{failure_table(result['matches'])}

## 8. 残余边界

- 单句样本缺少 pending 任务；continue / confirm / expand 的真实承接关系必须由上下文通道判定。
- 高频 bigram 只表示字面重合，不等同语义等价；同义改写缺口仍由现有 Dice 判据承担。
- 能力关键词先命中先定，只做路由标签细化，不替代卡片出价与授权校验。
"""


def main() -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rows = load_jsonl(LIVE_LABELS, "live-label") + load_jsonl(SYNTHETIC_FIXTURES, "synthetic-fixture")
    result = analyze_corpus(rows, policy_snapshot(), policy_resolver=resolve_policy)
    capability_hits = capability_coupling(rows)
    auth_hits = auth_coupling(rows)

    stem = f"intent_anchor_coupling_analysis_{date.today().isoformat()}"
    json_path = REPORT_DIR / f"{stem}.json"
    md_path = REPORT_DIR / f"{stem}.md"
    json_path.write_text(json.dumps({
        "result": result,
        "capability_coupling": capability_hits,
        "auth_coupling": auth_hits,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(result, capability_hits, auth_hits), encoding="utf-8")

    print(f"rows={result['row_count']} correct={result['metrics']['correct']} accuracy={result['metrics']['accuracy']}")
    print(md_path)
    print(json_path)


if __name__ == "__main__":
    main()
