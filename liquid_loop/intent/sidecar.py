"""只读意图侧车：在运行时循环旁记录对话意图判定，不参与派发决策。

边界（与影子层同口径 fail-open）：
- 只观测用户输入文本，输出分类记录；不改写 transcript、不触发工具、不阻断循环；
- 分类器抛异常时降级为 ``sidecar_error`` 记录，不抛给主循环；
- 纯字面判据，零模型、零向量依赖。
"""

from __future__ import annotations

from . import userintent


def observe_turn(text: object) -> dict:
    """观测一轮用户输入，返回意图记录。

    返回字段：``label`` / ``abstain`` / ``top_score`` / ``margin`` / ``probs``；
    分类器异常时返回 ``sidecar_error`` 与截断后的异常信息。
    概率分布同时落盘为待确认校准样本（pending），不参与派发决策。
    """
    try:
        detail = userintent.classify_detail("" if text is None else str(text))
        label = "" if detail["abstain"] else detail["label"]
        try:
            from . import calibration

            calibration.record(detail["probs"], label=label, pending=True)
        except Exception:
            pass  # 校准落盘失败不得影响侧车主记录
        return {
            "label": detail["label"],
            "abstain": detail["abstain"],
            "top_score": detail["top_score"],
            "margin": detail["margin"],
            "probs": detail["probs"],
        }
    except Exception as exc:  # fail-open：侧车不得影响主循环
        return {"sidecar_error": type(exc).__name__, "detail": str(exc)[:200]}
