"""只读意图侧车：在运行时循环旁记录对话意图判定，不参与派发决策。

## 输入 / 输出槽位
- 输入：一轮用户输入文本 ``text``。
- 输出记录：``label`` / ``abstain`` / ``top_score`` / ``margin`` / ``probs``；分类器异常时返回
  ``sidecar_error`` 与截断异常信息。概率分布落盘为待确认校准样本（pending）。

## 现行判定条件（fail-open，与影子层同口径）
- 只观测用户输入并输出分类记录；不改写 transcript、不触发工具、不阻断循环。
- 分类器异常 → 降级为 ``sidecar_error`` 记录，不抛给主循环。
- 纯字面判据，零模型、零向量依赖；记录不参与派发决策。

## 历史与边界依据
- 与影子层分工：影子旁跑覆写建议；侧车只做分类观察，不产生记忆动作。
"""

from __future__ import annotations

import logging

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
        except Exception as e:
            logging.getLogger(__name__).warning("calibration record failed: %s", e)
            pass  # 校准落盘失败不得影响侧车主记录
        try:
            from . import exemplar_registry as reg

            reg.record_turn(
                label=label,
                matched_phrase=detail.get("matched_phrase", ""),
                margin=detail["margin"],
                probs=detail["probs"],
                top_score=detail["top_score"],
                outcome=reg.PENDING,
            )
        except Exception as e:
            logging.getLogger(__name__).warning("exemplar record failed: %s", e)
            pass  # 结局落盘失败不得影响侧车主记录
        return {
            "label": detail["label"],
            "abstain": detail["abstain"],
            "top_score": detail["top_score"],
            "margin": detail["margin"],
            "probs": detail["probs"],
            "matched_phrase": detail.get("matched_phrase", ""),
        }
    except Exception as exc:  # fail-open：侧车不得影响主循环
        return {"sidecar_error": type(exc).__name__, "detail": str(exc)[:200]}
