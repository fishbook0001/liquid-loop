"""A/B 自适应判决原语 — 符号检验 + 序贯停止 + 按需补样。

动机（2026-12-07 飞哥令「优化 A/B 的自适应逻辑」）:
  旧判据 `verdict()` 对配对差值做正态近似 CI，n=5 时:
    - 4/5 胜 → CI [0.41, 1.19] 全正 → 判 improved（假阳）
    - 5/5 胜且方差为 0 → 半宽 0，区间退化成一点 → 任何硬编的 5 连胜都过
  正态近似在 n<30、差值为 0/1 时根本站不住。

本模块只做三件确定的事，零依赖:
  ① 符号检验（sign test）：只数"变好比变差多多少"，零差剔出并单独报
  ② 序贯 α 校正：每 look_every 对看一眼，Bonferroni 摊薄（保守，明写在案）
  ③ 自适应补样：按当前胜率反推"还差几对才够判"，不够就 continue，不硬下结论

明确不做:
  - 不估计效应幅度（那是 run_retained_ab_eval 里 deltas 的事）
  - 不做把 0/1 当连续的参数检验
"""

from __future__ import annotations

import math

__all__ = [
    "binom_sf", "sign_test", "needed_pairs", "adaptive_judge", "judge_evidence",
    "evidence_confidence",
]

DECISIONS = ("improved", "degraded", "no_effect", "insufficient_sample")


def binom_sf(k: int, n: int, p: float = 0.5) -> float:
    """精确单侧 P(X >= k | n, p)。整数求和，无浮点累积误差。"""
    if n <= 0:
        return 1.0
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    if p != 0.5:
        return _binom_sf_general(k, n, p)
    return sum(math.comb(n, i) for i in range(k, n + 1)) / (2 ** n)


def _binom_sf_general(k: int, n: int, p: float) -> float:
    total = 0.0
    for i in range(k, n + 1):
        total += math.comb(n, i) * (p ** i) * ((1 - p) ** (n - i))
    return total


def sign_test(deltas, higher_is_better: bool = True) -> dict:
    """配对差值 → 符号检验。零差剔除（不当作胜也不当作负）。"""
    xs = [float(d) for d in deltas if d is not None]
    if not higher_is_better:
        xs = [-x for x in xs]
    pos = sum(1 for x in xs if x > 0)
    neg = sum(1 for x in xs if x < 0)
    zero = sum(1 for x in xs if x == 0)
    n_eff = pos + neg
    # 两侧取多数侧，否则全负会被算成 p=1.0（单侧只看"正多于负"）
    p = binom_sf(max(pos, neg), n_eff) if n_eff else 1.0
    mean = (sum(xs) / len(xs)) if xs else 0.0
    return {
        "n_total": len(xs), "n_eff": n_eff, "positive": pos,
        "negative": neg, "zero": zero, "p_value": round(p, 6),
        "mean_delta": round(mean, 4),
    }


def needed_pairs(rate: float, alpha: float, current_n: int,
                 max_pairs: int = 40, look_every: int = 5,
                 max_looks: int = 4) -> int | None:
    """按当前胜率 rate 反推最小总对数 m，使 sign test 显著。

    乐观假设（rate 保持不变），只用来回答"还值不值得继续跑"。
    返回 None = 到 max_pairs 也判不出来。
    """
    if not (0 < rate <= 1):
        return None
    for m in range(max(current_n + 1, 1), max_pairs + 1):
        looks = min(max(1, m // look_every), max_looks)
        a = alpha / looks
        k = math.ceil(rate * m)
        if binom_sf(k, m) < a:
            return m
    return None


def adaptive_judge(deltas, alpha: float = 0.05, max_pairs: int = 40,
                   look_every: int = 5, higher_is_better: bool = True,
                   max_looks: int = 4) -> dict:
    """自适应判决。样本不够就 continue，不硬下 improved/neutral。"""
    st = sign_test(deltas, higher_is_better=higher_is_better)
    n_eff, pos, neg = st["n_eff"], st["positive"], st["negative"]
    looks = min(max(1, n_eff // look_every), max_looks) if n_eff else 1
    alpha_adj = alpha / looks
    st.update({"alpha": alpha, "alpha_adj": round(alpha_adj, 6), "looks": looks})

    if n_eff == 0:
        st.update({"decision": "no_effect", "continue": False, "needed_pairs": 0,
                   "note": "全部配对差为零，开关该原语没有任何可观测差异"})
        return st

    significant = st["p_value"] < alpha_adj
    if significant:
        decision = "improved" if pos > neg else "degraded"
        st.update({"decision": decision, "continue": False, "needed_pairs": 0,
                   "note": f"符号检验显著（p={st['p_value']} < α'={round(alpha_adj,6)}，"
                           f"{pos}胜/{neg}负，源码零差已剔除）"})
        return st

    if pos > neg and n_eff < max_pairs:
        rate = pos / n_eff
        need = needed_pairs(rate, alpha, n_eff, max_pairs=max_pairs,
                            look_every=look_every, max_looks=max_looks)
        st.update({"decision": "insufficient_sample", "continue": need is not None,
                   "needed_pairs": need or 0,
                   "note": (f"方向为正但未过阈值（{pos}/{n_eff}，p={st['p_value']}）；"
                            + (f"按当前胜率还需约 {need} 对" if need else "到上限也判不出") )})
        return st

    st.update({"decision": "no_effect",
               "continue": False, "needed_pairs": 0,
               "note": f"未达显著（{pos}胜/{neg}负，p={st['p_value']}）；负向也只是一次观测，不判 degraded"})
    return st


def evidence_confidence(positive: int, negative: int = 0,
                        cap: float = 0.9999) -> float:
    """证据强度分 = 1 − 单侧符号检验 p（多数侧）。全库唯一的"证据够不够"口径。

    这不是后验概率，是频率学派 p 的补；仅用于排序与门限，不做概率解释。

    对照旧口径 `min(n/5, 1.0)`（结晶模块）：n=5 直接满分，等于宣称 5 条证据
    已经"确定"。实际 5 条全胜 p=0.031，4 胜 1 负 p=0.188。统一后:
        n=1 → 0.500   n=3 → 0.875   n=5 → 0.969   n=7 → 0.992
    有反证时按多数侧算，天然低于全胜。
    """
    pos, neg = max(0, int(positive)), max(0, int(negative))
    n = pos + neg
    if n == 0:
        return 0.0
    p = binom_sf(max(pos, neg), n)
    return round(min(1.0 - p, cap), 6)


def judge_evidence(ev: dict, alpha: float = 0.05, max_pairs: int = 40,
                   look_every: int = 5) -> dict:
    """把 registry 里的 ab_evidence 字典转成自适应结论。

    兼容两种形态:
      A) {"deltas": [1,1,0,-1,1]}      → 真跑符号检验
      B) {"pairs": 5, "decision": "retain"} → 无逐对数据，只能标 strength
    """
    if not isinstance(ev, dict):
        return {"decision": "insufficient_sample", "continue": True,
                "note": "ab_evidence 不是对象"}
    deltas = ev.get("deltas")
    if isinstance(deltas, list) and deltas:
        out = adaptive_judge(deltas, alpha=alpha, max_pairs=max_pairs,
                             look_every=look_every,
                             higher_is_better=bool(ev.get("higher_is_better", True)))
        out["evidence_strength"] = "strong" if out["decision"] == "improved" else "weak"
        return out

    pairs = int(ev.get("pairs") or ev.get("n") or 0)
    decision = str(ev.get("decision") or "").lower()
    if pairs >= max(5, look_every) and decision in ("improved", "positive"):
        return {"decision": "improved", "pairs": pairs, "evidence_strength": "declared",
                "note": "无逐对数据，仅有声明式 improved（强度=declared，不参与显著性判定）"}
    return {"decision": "insufficient_sample", "pairs": pairs, "continue": pairs < 5,
            "evidence_strength": "weak",
            "note": "无逐对 deltas，无法做符号检验；缺 deltas 即视为弱证据"}
