#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
语料抽取 + 清洗 + 模板遮蔽聚类 + 多样性指标计算（可复跑）。

输入（macOS 本机，UTF-8 JSONL，每行一个 JSON 对象）：
  RAW = .../agents/m_0cwE7XHjtOc/system/trajectory.jsonl

输出（全部落在本脚本所在目录）：
  turns.jsonl    清洗后每轮记录 {idx, text, ts, len}
  clusters.csv   模板簇表 {cluster_id, template, count, share, examples, cluster_type}
  metrics.json   供 diversity.md 引用的全部计数与占比（数字均来自本次实跑）

口径说明见 diversity.md「1. 清洗口径与最终条数」。
运行：/opt/homebrew/bin/python3 extract.py
"""

import json
import re
import os
import csv
import collections

# ----------------------------------------------------------------------------
# 路径
# ----------------------------------------------------------------------------
RAW = ("/Users/feixubuke/Library/Application Support/DoubaoWork/Default/"
       ".doubaowork/agent_mode/workspace/.sessions/38439351170988034/"
       "agents/m_0cwE7XHjtOc/system/trajectory.jsonl")
OUT_DIR = os.path.dirname(os.path.abspath(__file__))
TURNS_PATH = os.path.join(OUT_DIR, "turns.jsonl")
CLUSTERS_PATH = os.path.join(OUT_DIR, "clusters.csv")
METRICS_PATH = os.path.join(OUT_DIR, "metrics.json")

# ----------------------------------------------------------------------------
# 1) 清洗：harness 注入标签块（成对标签整体剥离，保留块外真实用户文本）
# ----------------------------------------------------------------------------
HARNESS_TAGS = [
    "system-reminder", "background", "agent-hint", "project-directories",
    "current-state", "constraint", "information", "in-app-browser-context",
    "state-transition", "what-you-can-do", "subagent-result", "task-id",
    "agent-name", "status", "summary", "result", "usage", "current-date",
    "skill", "name", "path", "system-instruction", "skill-roots",
]

_TAG_PAIR = {
    tag: re.compile(r"<%s\b[^>]*>.*?</%s>" % (tag, tag), re.S | re.I)
    for tag in HARNESS_TAGS
}
_TAG_SELF = {
    tag: re.compile(r"<%s\b[^>]*/>" % tag, re.I)
    for tag in HARNESS_TAGS
}


def strip_harness(text: str) -> str:
    """剥离 harness 注入标签块；返回块外残余文本。"""
    if not isinstance(text, str):
        text = json.dumps(text, ensure_ascii=False)
    t = text
    for _ in range(5):  # 嵌套/叠写多轮剥离
        for tag in HARNESS_TAGS:
            t = _TAG_PAIR[tag].sub(" ", t)
            t = _TAG_SELF[tag].sub(" ", t)
    return t.strip()


# ----------------------------------------------------------------------------
# 2) 清洗：助手侧自述 / 跨代理汇报（被持久化成 user 角色的执行日志与交接报告）
# ----------------------------------------------------------------------------
# 句首助手第一人称执行口吻
VOICE_PREFIX = re.compile(
    r"^\s*(收到|核验完毕|核验结论|回复如下|已完成。汇总|备份完成|交接收到|"
    r"飞哥，收到|飞哥一句话|豆包侧|收口确认收到|三个洞察都站得住|是的——|"
    r"行，你不信|先 c≥1|「全量执行待拍板」收到|「修」=)"
)
# 正文强执行轨迹标记（实测/落库/汇报用语，非用户指令）
TRACE_BODY = re.compile(
    r"selfcheck ok|RC=0|RC=\d|memory_id=|registry_scope|CDP 存活|"
    r"SOP 已加载|curl 铁律|bash_guard|合规清理完成|落地完成|已闭环|已落盘|"
    r"claim_gate|取证门|独立复验|独立实测验证"
)
SOUL_PREFIX = re.compile(r"^\s*\[SOUL\b")


def is_assistant_narration(text: str) -> bool:
    return bool(VOICE_PREFIX.search(text) or TRACE_BODY.search(text)
                or SOUL_PREFIX.search(text))


# ----------------------------------------------------------------------------
# 3) 清洗：纯配置/附件占位（剥掉粘贴的代码块与注释/YAML 结构后无任何自然语言）
# ----------------------------------------------------------------------------
_FENCE = re.compile(r"```.*?```", re.S)
_COMMENT_LINE = re.compile(r"^\s*#.*$", re.M)
_YAML_LINE = re.compile(
    r"^\s*(-\s+id:|name:|config:|providers:|apiKey:|api:|baseURL:|"
    r"defaultContextWindow:|defaultMaxTokens:|defaultInput:|models:|"
    r"- id:|provider:|model:|input:|text)$", re.M)
_CJK = re.compile(r"[\u4e00-\u9fff]")
_LATIN_WORD = re.compile(r"[a-zA-Z]{2,}")


def has_natural_language(text: str) -> bool:
    t = _FENCE.sub(" ", text)
    t = _COMMENT_LINE.sub(" ", t)
    t = _YAML_LINE.sub(" ", t)
    return bool(_CJK.search(t) or _LATIN_WORD.search(t))


# 粘贴型配置/代码结构标记（仅有这些结构、且剥掉后无自然语言才算占位）
_PASTED_STRUCTURE = re.compile(
    r"```|Your patch layer|^\s*#\s|providers:|baseURL:|apiKey:|defaultContextWindow",
    re.M)


def is_pasted_config_placeholder(text: str) -> bool:
    """纯粘贴的配置/代码占位：带结构标记，且剥掉后无任何自然语言/有效词。"""
    if not _PASTED_STRUCTURE.search(text):
        return False
    return not has_natural_language(text)


# ----------------------------------------------------------------------------
# 主流程：读取 + 分步过滤
# ----------------------------------------------------------------------------
def load_rows():
    rows = []
    with open(RAW, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def clean(rows):
    counters = collections.Counter()
    turns = []
    for raw in rows:
        counters["raw_lines"] += 1
        role = raw.get("role")
        if role != "user":
            counters["drop_non_user_role_" + str(role)] += 1
            continue
        counters["role_user"] += 1
        if re.search(r"<system-reminder>|<background>|<agent-hint>|<project-directories>",
                     raw.get("content") or ""):
            counters["user_with_harness_block"] += 1

        residual = strip_harness(raw.get("content", ""))
        if not residual:
            counters["drop_harness_residual_empty"] += 1
            continue
        counters["after_harness_strip"] += 1
        if re.search(r"<system-reminder>|<background>|<agent-hint>|<project-directories>",
                     raw.get("content") or ""):
            counters["retained_from_harness_block"] += 1

        if is_assistant_narration(residual):
            counters["drop_assistant_narration"] += 1
            continue

        if is_pasted_config_placeholder(residual):
            counters["drop_config_attachment_placeholder"] += 1
            continue

        counters["kept"] += 1
        turns.append(residual)
    return turns, counters


# ----------------------------------------------------------------------------
# 4) 模板遮蔽 + 归一（槽位 → 占位符；再去空白/标点/全半角/大小写）
# ----------------------------------------------------------------------------
def mask_skeleton(text: str) -> str:
    t = text
    # 代码围栏整体
    t = _FENCE.sub(" <CODE> ", t)
    # 抖音整段分享串：起始版本号 + “复制打开抖音 …” + URL + 非中文口令后缀，
    # 吃到下一段中文（用户动作词）为止；可一段内连续多次出现
    t = re.sub(
        r"\d+\.\d+\s*复制打开抖音.*?https?://\S+[^\u4e00-\u9fff]*",
        " <DOUYIN> ", t, flags=re.S)
    # 残留的“复制打开抖音”片段（无 URL 时）
    t = re.sub(r"复制打开抖音[^\u4e00-\u9fff]*", " <DOUYIN> ", t)
    t = re.sub(r"【[^】]*(?:作品|图文)】", " <SHARE_TITLE> ", t)
    # 其余 URL
    t = re.sub(r"https?://\S+", " <URL> ", t)
    # 路径
    t = re.sub(r"~/[\w./-]+", " <PATH> ", t)
    t = re.sub(r"/Volumes/[\w./-]+", " <PATH> ", t)
    t = re.sub(r"(?<![\w])/[\w][\w./-]*", " <PATH> ", t)
    # 反引号标识符
    t = re.sub(r"`[^`]+`", " <ID> ", t)
    # 文件名
    t = re.sub(
        r"[\w-]+\.(?:py|md|jsonl|json|tsv|txt|csv|yaml|yml|js|ts|sh|c|h|cpp|"
        r"rs|go|toml|ini|plist|log|mp4|mp3|png|jpe?g|pdf|docx?|xlsx?|zip|tar|gz)",
        " <FILE> ", t)
    # 版本号
    t = re.sub(r"v\d+\.\d+(?:\.\d+)?", " <VER> ", t)
    # 日期
    t = re.sub(r"\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?", " <DATE> ", t)
    t = re.sub(r"(?<![\d/])\d{1,2}/\d{1,2}(?![\d/])", " <DATE> ", t)
    # 邮箱
    t = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", " <EMAIL> ", t)
    # 数字
    t = re.sub(r"\d+(?:\.\d+)?", " <NUM> ", t)
    # 蛇形/驼峰标识符
    t = re.sub(r"[a-z]+(?:_[a-z0-9]+)+", " <ID> ", t)
    t = re.sub(r"[a-z]+(?:[A-Z][a-z0-9]*)+", " <ID> ", t)
    return t


def normalize(skeleton: str) -> str:
    t = skeleton.lower()
    # 去除全部空白
    t = re.sub(r"\s+", "", t)
    # 去除标点（半角 + 全角）
    t = re.sub(r"[^\w\u4e00-\u9fff<>/]", "", t)
    # 折叠连续相同占位符（如 <NUM><NUM>）
    t = re.sub(r"(<(?:URL|PATH|FILE|ID|NUM|DATE|VER|EMAIL|CODE|DOUYIN|SHARE_TITLE)>)\1+", r"\1", t)
    # 折叠“同一条分享 + 同一动作词”的重复单元（多连投不计为不同意图骨架）
    t = re.sub(r"(<douyin>[\u4e00-\u9fff]+)\1+", r"\1", t)
    return t


def skeleton_of(text: str) -> str:
    return normalize(mask_skeleton(text))


# ----------------------------------------------------------------------------
# 5) 结构类型判定（互斥，按优先级）
# ----------------------------------------------------------------------------
_ACTION_VERBS = [
    "调研", "解析", "审计", "执行", "落地", "继续", "暂停", "关闭", "打开",
    "删除", "清理", "备份", "安装", "读取", "查看", "总结", "蒸馏", "对比",
    "修复", "重启", "搜索", "解读", "梳理", "核对", "导出", "导入", "配置",
    "更新", "重命名", "复制", "移动", "压缩", "解压", "卸载", "启动", "停止",
    "提交", "记录", "预测", "推荐", "分析", "补", "落", "蒸", "做", "查",
    "跑", "改", "修", "转", "发", "给", "出", "停", "开", "删", "清", "备",
    "读", "看", "写", "测", "试", "转", "升", "降", "装",
]
_CONFIRM = re.compile(
    r"^\s*(好+的?|行|可以|ok|okay|接受(你的建议)?|同意(你的建议)?|中|嗯+|"
    r"哦+|批准|对|是的|是|妥|成|确认|全做|全执行|执行吧|好吧)\s*[。！!~～]*$")
_HAS_SLOT = re.compile(
    r"https?://|v\.douyin\.com|复制打开抖音|/Volumes/|~/|/[\w]+/[\w.]+|\.(py|md|json|"
    r"tsv|txt|csv|yaml|yml|js|ts|sh|plist|log|mp4|mp3|png|jpe?g|pdf|docx?|xlsx?|zip)|附件")
_CJK_CHAR = re.compile(r"[\u4e00-\u9fff]")


def structure_type(text: str) -> str:
    s = text.strip()
    if not (_CJK_CHAR.search(s) or _LATIN_WORD.search(s)):
        return "纯标点或空"
    if _HAS_SLOT.search(s):
        return "投料型"
    if _CONFIRM.match(s):
        return "确认型"
    cjk = len(_CJK_CHAR.findall(s))
    if cjk <= 4 and any(v in s for v in _ACTION_VERBS):
        return "单动词指令型"
    if len(s) > 80:
        return "长论述型"
    return "其他"


# ----------------------------------------------------------------------------
# 6) 缺失来源：语料内计数证据
# ----------------------------------------------------------------------------
def missing_evidence(turns):
    n = len(turns)

    def cnt(pat):
        return sum(1 for t in turns if re.search(pat, t, re.I))

    ev = {}
    # 否定/纠正词
    ev["negation_correct"] = cnt(r"不是|不对|错了|错了吧|不是这样|反过来|搞错|偏了|不对吧")
    # 疑问句式
    ev["question"] = cnt(r"[？?]|吗|怎么|为什么|哪些|哪个|是不是|有没有|多少|几")
    # 英文：含英文单词 / 纯英文句（无中文）
    ev["contains_english_word"] = cnt(r"[a-zA-Z]{4,}")
    ev["pure_english"] = sum(
        1 for t in turns if re.search(r"[a-zA-Z]{4,}", t) and not _CJK_CHAR.search(t))
    # 客服/事务型槽位句
    ev["slot_booking"] = cnt(
        r"帮我订|预约|几点|多少钱|地址|电话|客服|退款|订单|快递|机票|酒店|餐厅|付款|发票")
    # 指向第三方/多人对话（@ 在本语料里是抖音口令噪声，不计入）
    ev["third_party_address"] = cnt(r"转给|vera|marvis|客户|对方|飞哥|同事|老板")
    # 寒暄/闲聊
    ev["greeting_smalltalk"] = cnt(r"你好|在吗|哈喽|hi\b|hello|谢谢|辛苦了")
    # 长论述：>80 字；其中不含链接/文件槽位的纯文字长论述
    ev["long_discourse"] = sum(1 for t in turns if len(t.strip()) > 80)
    ev["long_nonslot"] = sum(
        1 for t in turns if len(t.strip()) > 80 and not _HAS_SLOT.search(t))
    # 含数字槽位
    ev["slot_number"] = sum(1 for t in turns if re.search(r"\d", t))
    # 粘贴代码围栏
    ev["paste_code"] = sum(1 for t in turns if "```" in t)
    # 依赖上文的省略指代词（这/那/它/刚才/上轮/这轮/上面）
    ev["context_ellipsis"] = cnt(r"这个|那个|上面|刚才|上轮|这轮|它|这条|上面那个")
    ev["n_turns"] = n
    return ev


# ----------------------------------------------------------------------------
# 聚类 + 指标
# ----------------------------------------------------------------------------
def cluster(turns):
    groups = collections.defaultdict(list)
    for i, t in enumerate(turns):
        groups[skeleton_of(t)].append(i)
    clusters = []
    for cid, (sk, idxs) in enumerate(
            sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))):
        examples = [turns[j] for j in idxs[:3]]
        types = collections.Counter(structure_type(turns[j]) for j in idxs)
        clusters.append({
            "cluster_id": cid,
            "template": sk if sk else "<EMPTY>",
            "count": len(idxs),
            "examples": examples,
            "cluster_type": types.most_common(1)[0][0],
        })
    return clusters


def compute_metrics(turns, clusters, counters, image_turn_count):
    n = len(turns)
    total = sum(c["count"] for c in clusters)

    # 簇分布
    top20 = clusters[:20]
    longtail = [c for c in clusters if c["count"] == 1]
    longtail_turns = sum(c["count"] for c in longtail)

    # 同构簇：size>=5 且簇内骨架完全一致（本表按精确骨架聚类，天然满足）
    homo = [c for c in clusters if c["count"] >= 5]
    homo_turns = sum(c["count"] for c in homo)

    # 结构类型分布（按轮次）
    struct = collections.Counter(structure_type(t) for t in turns)

    # 模板覆盖累积曲线
    counts_sorted = sorted((c["count"] for c in clusters), reverse=True)
    cum = 0
    need50 = need80 = None
    for k, cnt in enumerate(counts_sorted, start=1):
        cum += cnt
        if need50 is None and cum / n >= 0.50:
            need50 = k
        if need80 is None and cum / n >= 0.80:
            need80 = k

    metrics = {
        "cleaning": dict(counters),
        "n_turns": n,
        "n_clusters": len(clusters),
        "n_unique_templates": len(clusters),
        "top20": [
            {"cluster_id": c["cluster_id"], "template": c["template"],
             "count": c["count"], "share_round": round(c["count"] / n, 6),
             "cluster_type": c["cluster_type"]}
            for c in top20
        ],
        "longtail": {
            "n_clusters_count1": len(longtail),
            "share_of_templates": round(len(longtail) / len(clusters), 6),
            "turns": longtail_turns,
            "share_of_rounds": round(longtail_turns / n, 6),
        },
        "homogeneous": {
            "definition": "簇 size>=5，且簇内成员遮蔽归一后骨架完全相同（本表按精确骨架聚类，簇内天然同构）",
            "size_threshold": 5,
            "n_homo_clusters": len(homo),
            "share_of_templates": round(len(homo) / len(clusters), 6),
            "homo_turns": homo_turns,
            "share_of_rounds": round(homo_turns / n, 6),
        },
        "structure": {
            k: {"count": v, "share": round(v / n, 6)}
            for k, v in struct.most_common()
        },
        "coverage": {
            "top50_turns": sum(counts_sorted[:50]),
            "top50_share_rounds": round(sum(counts_sorted[:50]) / n, 6),
            "templates_for_50pct": need50,
            "templates_for_80pct": need80,
        },
        "image_attachment_turns": image_turn_count,
        "missing_evidence": missing_evidence(turns),
    }
    return metrics


def main():
    rows = load_rows()
    turns, counters = clean(rows)

    # 图片附件轮：清洗前 image_link_list 且残余有文本
    image_turn_count = 0
    for raw in rows:
        if raw.get("role") != "user":
            continue
        if "image_link_list" in raw:
            if strip_harness(raw.get("content", "")):
                image_turn_count += 1

    # 写 turns.jsonl
    with open(TURNS_PATH, "w", encoding="utf-8") as f:
        for idx, text in enumerate(turns):
            rec = {"idx": idx, "text": text, "ts": None, "len": len(text)}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    clusters = cluster(turns)
    metrics = compute_metrics(turns, clusters, counters, image_turn_count)

    # 写 clusters.csv
    with open(CLUSTERS_PATH, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["cluster_id", "template", "count", "share", "examples", "cluster_type"])
        for c in clusters:
            share = round(c["count"] / len(turns), 6)
            examples = " ⏐ ".join(e.replace("\n", " ").strip() for e in c["examples"])
            w.writerow([c["cluster_id"], c["template"], c["count"], share, examples, c["cluster_type"]])

    with open(METRICS_PATH, "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)

    # 控制台留痕
    print("raw_lines:", counters["raw_lines"])
    print("role_user:", counters["role_user"])
    print("after_harness_strip:", counters["after_harness_strip"])
    print("drop_assistant_narration:", counters["drop_assistant_narration"])
    print("drop_config_attachment_placeholder:", counters["drop_config_attachment_placeholder"])
    print("kept turns:", len(turns))
    print("clusters:", len(clusters))
    print("homogeneous rounds share:", metrics["homogeneous"]["share_of_rounds"])
    print("coverage 50% templates:", metrics["coverage"]["templates_for_50pct"],
          "| 80% templates:", metrics["coverage"]["templates_for_80pct"])


if __name__ == "__main__":
    main()
