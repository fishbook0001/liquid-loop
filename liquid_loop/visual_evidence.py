#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""visual_evidence_sidecar：视觉证据旁挂 + 粒度路由（MemEye 蒸馏候选 1 落地）

来源：MemEye: A Visual-Centric Evaluation Framework for Multimodal Agent Memory
      arXiv:2605.15128（2026-05-14，Rutgers / Notre Dame / Princeton / UMN）
      军师调研 junshi_doubao_20261203_02_candidate01

核心不变量：
  1. 文本证据可以旁挂原图引用（img:// 本地路径 + 可选 region），但不把图塞进
     content，不引入图像 embedding，守液环「禁向量」铁律。
  2. 视觉证据有粒度（X1 场景 / X2 区域 / X3 实例 / X4 像素）。查询要求的粒度
     高于证据实际粒度时，不允许用 caption 冒充细节，必须标 revalidate。
  3. 语义相关不等于当前有效。已被 superseded_by / invalidated_at 标记的视觉
     证据一律 stale，不参与当前回答，只给 revalidate。
  4. 缺原图、路径不存在、时间戳缺失 → 一律降级 caption_only / unknown，
     不伪造像素级细节；任何异常都不抛出，返回可解释的 gate 结果。

边界：
  - 只认 `img://` scheme，避免把任意字符串当文件路径。
  - 只检查文件存在，不读取/解码图像；不依赖 PIL、不依赖模型。
  - 默认只标注、不重排 recall 顺序；调用方可按 visual_gate.allowed 自行过滤。
"""
from __future__ import annotations

import os
import re
from typing import Any

VISUAL_GRANULARITIES = ("X1", "X2", "X3", "X4")
_GRANULARITY_ALIASES = {
    "x1": "X1", "scene": "X1", "场景": "X1",
    "x2": "X2", "region": "X2", "区域": "X2",
    "x3": "X3", "instance": "X3", "实例": "X3",
    "x4": "X4", "pixel": "X4", "像素": "X4",
}
_MODE_BY_GRANULARITY = {
    "X1": "scene",
    "X2": "region",
    "X3": "instance",
    "X4": "pixel",
}
_MODE_RANK = {
    "caption_only": 0,
    "scene": 1,
    "raw_unclassified": 1,
    "region": 2,
    "instance": 3,
    "pixel": 4,
}
_REQUEST_RANK = {"X1": 1, "X2": 2, "X3": 3, "X4": 4}

_REGION_RE = re.compile(
    r"(?:^|&)region=(\d+),(\d+),(\d+),(\d+)(?:&|$)"
)

# 高粒度意图词：只做确定性关键词，不调模型。命中越靠右优先级越高。
_X4_HINTS = (
    "像素", "坐标", "rgb", "颜色值", "第几行", "第几列", "哪个字", "字体",
    "放大", "局部裁", "ocr", "截图里", "精确位置", "pixel",
)
_X3_HINTS = (
    "哪个物体", "哪个图标", "哪个按钮", "哪个型号", "哪辆车", "哪个人",
    "谁", "哪张", "哪个", "实例", "图标", "按钮", "车牌", "人脸", "标识",
)
_X2_HINTS = (
    "左侧", "右侧", "上方", "下方", "左上", "右下", "区域", "角落",
    "附近", "背景", "画面中", "边缘", "中间",
)
_VISUAL_CONTEXT = (
    "图", "截图", "画面", "照片", "视频", "像素", "图标", "按钮", "屏幕",
    "界面", "外观", "颜色", "物体", "人脸", "车牌", "场景", "镜头", "视觉",
    "角", "位置", "写着", "显示", "看到", "第几行", "行",
)


def _get(obj: Any, key: str, default: Any = "") -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def normalize_granularity(value: Any) -> str:
    """把 X1/X2/X3/X4、scene/region/instance/pixel、场景/区域/实例/像素归一。"""
    raw = str(value or "").strip().lower()
    if not raw:
        return ""
    if raw.upper() in VISUAL_GRANULARITIES:
        return raw.upper()
    return _GRANULARITY_ALIASES.get(raw, "")


def infer_query_granularity(query: str) -> str:
    """从查询文本推断所需视觉粒度；默认 X1（场景级，caption 可答）。

    没有视觉语境时一律 X1，避免“哪个方案更好”这类纯文本比较被误判成 X3。
    """
    q = str(query or "").lower()
    if not any(h in q for h in _VISUAL_CONTEXT):
        return "X1"
    if any(h in q for h in _X4_HINTS):
        return "X4"
    if any(h in q for h in _X3_HINTS):
        return "X3"
    if any(h in q for h in _X2_HINTS):
        return "X2"
    return "X1"


def parse_visual_ref(ref: Any) -> dict:
    """解析 img://path#region=x,y,w,h。

    只认 img:// scheme；`#` 后只解析 region，其他 fragment 忽略但保留在 raw。
    返回 {ok, path, region, available, reason}，永不抛异常。
    """
    raw = str(ref or "").strip()
    if not raw:
        return {"ok": False, "raw": "", "path": "", "region": [],
                "available": False, "reason": "empty_ref"}
    if not raw.startswith("img://"):
        return {"ok": False, "raw": raw, "path": "", "region": [],
                "available": False, "reason": "not_img_scheme"}

    body = raw[len("img://"):]
    path_part, sep, frag = body.partition("#")
    region = []
    m = _REGION_RE.search(frag) if sep else None
    if m:
        try:
            region = [int(x) for x in m.groups()]
        except Exception:
            region = []

    path = os.path.expanduser(path_part)
    if not path:
        return {"ok": False, "raw": raw, "path": "", "region": region,
                "available": False, "reason": "empty_path"}
    try:
        available = os.path.isfile(path)
    except Exception:
        available = False
    return {
        "ok": available,
        "raw": raw,
        "path": path,
        "region": region,
        "available": available,
        "reason": "" if available else "path_not_found",
    }


def annotate_evidence(obj: Any) -> dict:
    """给 Evidence / 候选 dict 生成视觉旁挂元数据。只读、无副作用。"""
    ref = str(_get(obj, "visual_ref", "") or "")
    granularity = normalize_granularity(_get(obj, "visual_granularity", ""))
    raw_region = _get(obj, "visual_region", [])
    if isinstance(raw_region, (list, tuple)):
        region = [int(x) for x in raw_region if str(x).lstrip("-").isdigit()][:4]
    else:
        region = []
    parsed = parse_visual_ref(ref) if ref else {
        "ok": False, "raw": "", "path": "", "region": [],
        "available": False, "reason": "no_visual_ref",
    }
    if not region and parsed["region"]:
        region = parsed["region"]

    has_visual = bool(ref or granularity)
    if not parsed["available"]:
        mode = "caption_only"
        coverage = "caption_only"
    elif granularity:
        mode = _MODE_BY_GRANULARITY.get(granularity, "raw_unclassified")
        coverage = "raw"
    else:
        mode = "raw_unclassified"
        coverage = "raw"

    superseded_by = str(_get(obj, "superseded_by", "") or "")
    invalidated_at = str(_get(obj, "invalidated_at", "") or "")
    valid_from = str(_get(obj, "valid_from", "") or "")
    timestamp = str(_get(obj, "timestamp", "") or "")
    if superseded_by or invalidated_at:
        authority = "stale"
    elif valid_from or timestamp:
        authority = "current"
    else:
        authority = "unknown"

    return {
        "has_visual": has_visual,
        "visual_ref": ref,
        "visual_path": parsed["path"],
        "visual_region": region,
        "visual_granularity": granularity,
        "visual_mode": mode,
        "visual_coverage": coverage,
        "visual_authority": authority,
        "visual_reason": parsed["reason"],
    }


def evaluate_visual_candidate(candidate: Any,
                              requested_granularity: str = "X1") -> dict:
    """按查询粒度与时序有效性给出放行/降级判断。

    返回 {allowed, reason, action, mode, authority, requested}。
      allowed=False + action=revalidate → 不得用该证据回答细节，须重取证/换新图。
      allowed=True + degraded=True → 只可回答场景级，不得声称看清细节。
    """
    ann = annotate_evidence(candidate)
    requested = normalize_granularity(requested_granularity) or "X1"
    req_rank = _REQUEST_RANK.get(requested, 1)

    if not ann["has_visual"]:
        if req_rank >= 2:
            return {"allowed": False, "degraded": False,
                    "reason": "caption_only_cannot_answer_granularity",
                    "action": "revalidate", "mode": "text_only",
                    "authority": "n/a", "requested": requested}
        return {"allowed": True, "degraded": True, "reason": "text_only_scene_level",
                "action": "", "mode": "text_only", "authority": "n/a",
                "requested": requested}

    if ann["visual_authority"] == "stale":
        return {"allowed": False, "degraded": False, "reason": "stale_visual_evidence",
                "action": "revalidate", "mode": ann["visual_mode"],
                "authority": ann["visual_authority"], "requested": requested}

    if ann["visual_authority"] == "unknown":
        return {"allowed": False, "degraded": False, "reason": "visual_authority_unknown",
                "action": "revalidate", "mode": ann["visual_mode"],
                "authority": ann["visual_authority"], "requested": requested}

    got_rank = _MODE_RANK.get(ann["visual_mode"], 0)

    if req_rank >= 2 and ann["visual_coverage"] != "raw":
        return {"allowed": False, "degraded": False,
                "reason": "caption_only_cannot_answer_granularity",
                "action": "revalidate", "mode": ann["visual_mode"],
                "authority": ann["visual_authority"], "requested": requested}

    if req_rank <= 1 and ann["visual_coverage"] != "raw":
        return {"allowed": True, "degraded": True,
                "reason": "caption_only_scene_level", "action": "",
                "mode": ann["visual_mode"], "authority": ann["visual_authority"],
                "requested": requested}

    if got_rank < req_rank:
        return {"allowed": False, "degraded": False,
                "reason": "visual_granularity_insufficient",
                "action": "revalidate", "mode": ann["visual_mode"],
                "authority": ann["visual_authority"], "requested": requested}

    return {"allowed": True, "degraded": req_rank <= 1,
            "reason": "visual_evidence_sufficient", "action": "",
            "mode": ann["visual_mode"], "authority": ann["visual_authority"],
            "requested": requested}


def route_candidates(candidates: list, query: str = "",
                     requested_granularity: str = "") -> list:
    """给候选列表附加视觉字段与 visual_gate；默认不改变顺序、不丢候选。

    带视觉元数据的候选写全字段；纯文本候选在 X2+ 查询下也标 gate，
    让调用方知道“这段文字答不了细节”，但不从结果里删除。
    """
    requested = normalize_granularity(requested_granularity) or infer_query_granularity(query)
    req_rank = _REQUEST_RANK.get(requested, 1)
    out = []
    for c in candidates or []:
        d = dict(c) if isinstance(c, dict) else dict(vars(c))
        ann = annotate_evidence(c)
        if ann["has_visual"]:
            d.update({
                "visual_ref": ann["visual_ref"],
                "visual_region": ann["visual_region"],
                "visual_granularity": ann["visual_granularity"],
                "visual_mode": ann["visual_mode"],
                "visual_coverage": ann["visual_coverage"],
                "visual_authority": ann["visual_authority"],
                "visual_gate": evaluate_visual_candidate(c, requested),
            })
        elif req_rank >= 2:
            d["visual_gate"] = evaluate_visual_candidate(c, requested)
        out.append(d)
    return out


def collect_revalidations(routed_candidates: list) -> list:
    """收集被 gate 拦下的视觉证据，供 RecallResult 暴露给调用方。"""
    out = []
    for c in routed_candidates or []:
        gate = c.get("visual_gate") or {}
        if gate.get("allowed") is False:
            out.append({
                "id": c.get("id", ""),
                "reason": gate.get("reason", ""),
                "action": gate.get("action", ""),
                "requested": gate.get("requested", ""),
                "mode": gate.get("mode", ""),
                "authority": gate.get("authority", ""),
            })
    return out
