"""判定三态化 + 判定溯源闭环的回归测试。

两条原语都来自 2026-12-11 的两份军师调研：
  - judge_three_state      ← Felix Rieseberg 访谈（弱批评≠无法判定）
  - judging_provenance_loop ← OpenWorker 治理四层（判定必须能回填真实结局）

三态的核心断言只有一条：judge 的 False 是三个不同结论的折叠，judge3 不能折。
"""

from __future__ import annotations

import json

import pytest

from liquid_loop.intent import shadow
from liquid_loop.intent.semantic import (
    DEC_DISJOINT,
    DEC_INSUFFICIENT,
    DEC_SUPERSEDE,
    LOW_BAND,
    SemanticMatcher,
    semantic_available,
)

# 复用 18 case 里的四组，它们各自落在三态的不同区间
CASE_SUPERSEDE = (
    "发布前必须先在 staging 跑一遍完整用例，全部通过才允许打 tag",
    "上线流程：先在预发布环境跑全量测试，通过后才允许标记版本",
)
CASE_GRAY_NEG = (  # C4：同名不同域，实测 0.6332，落在灰区
    "工具调用超时是 120 秒，超时后重试一次",
    "磁盘配额每月核查一次，超限只告警不阻断",
)
CASE_GRAY_POS = (  # C7：同义改写，实测 0.7118，阈值卡住但语义确实是同一条
    "所有报告只用 Markdown 格式，结论写在最前面",
    "对外文书一律用 Markdown，开头先给结论",
)
CASE_DISJOINT = (
    "数据库连接超时是 5 秒，超时直接回滚事务",
    "邮件签名统一加职务行",
)


@pytest.fixture(scope="module")
def matcher():
    available, reason = semantic_available()
    if not available:
        pytest.skip(reason)
    return SemanticMatcher()


def test_three_state_supersede(matcher):
    dec, score, pick = matcher.judge3(CASE_SUPERSEDE[0], [CASE_SUPERSEDE[1]])
    assert dec == DEC_SUPERSEDE
    assert score >= matcher.threshold
    assert pick == CASE_SUPERSEDE[1]


def test_three_state_disjoint_is_really_low(matcher):
    """C15 无关主题：分数低到任何下限之下，必须判 disjoint 且不返回 pick。"""
    dec, score, pick = matcher.judge3(CASE_DISJOINT[0], [CASE_DISJOINT[1]], low_band=0.45)
    assert dec == DEC_DISJOINT
    assert score < 0.45
    assert pick is None


@pytest.mark.parametrize("pair", [CASE_GRAY_NEG, CASE_GRAY_POS])
def test_gray_band_is_insufficient_when_enabled(matcher, pair):
    """显式打开灰区（low_band=0.45）时，灰区必须报 insufficient。

    C4 是「确实不是同一条」，C7 是「是同一条但我没把握」——这两句旧 judge 都返回
    False，但性质完全不同。灰区能把它俩从 disjoint 里摘出来，这正是三态的意义。

    注意 0.45 只在显式传参时生效；默认是关闭的，原因见下一个测试。
    """
    dec, score, _ = matcher.judge3(pair[0], [pair[1]], low_band=0.45)
    assert score < matcher.threshold
    assert dec == DEC_INSUFFICIENT


def test_low_band_none_explicitly_disables(matcher):
    """传 low_band=None 必须能显式关掉灰区。

    这一条是为了锁住坑：早先的写法是 `LOW_BAND if low_band is None else low_band`，
    全局默认也是 None，于是「用默认」和「显式关闭」分不开——一旦环境变量开了灰区，
    调用方就再也关不掉。现在用独立哨兵区分，None 明确表示关闭。
    """
    dec, score, _ = matcher.judge3(CASE_GRAY_NEG[0], [CASE_GRAY_NEG[1]], low_band=None)
    assert score < matcher.threshold
    assert dec == DEC_DISJOINT


@pytest.mark.parametrize("bad", [0.0, -0.1])
def test_low_band_non_positive_rejected(matcher, bad):
    """0 或负数会让 best>=lb 恒真，把每条都静默判成灰区——必须报错而不是全灰。"""
    with pytest.raises(ValueError):
        matcher.judge3(CASE_GRAY_NEG[0], [CASE_GRAY_NEG[1]], low_band=bad)


def test_gray_off_by_default(matcher):
    """默认 LOW_BAND=None，不产生灰区，行为退化成二值 + 两类判不准。

    这个默认值是实测倒逼的，不是拍脑袋保守：真实库 903 对里无关对的中位数就有
    0.5666，任何固定绝对下限都会卷进绝大多数对撞；而正例 C7 才 0.6086，
    抬低下限又会被判成 disjoint。绝对分数区间在当前模型上没有判别力。
    """
    if LOW_BAND is not None:
        pytest.skip("环境里设了 LIQUID_INTENT_LOW_BAND，默认行为不适用")
    dec, score, _ = matcher.judge3(CASE_GRAY_NEG[0], [CASE_GRAY_NEG[1]])
    assert score < matcher.threshold
    assert dec == DEC_DISJOINT


def test_empty_new_is_insufficient_not_disjoint(matcher):
    """剥完出处只剩空壳，是「信息不足」，不是「不重复」。"""
    dec, score, pick = matcher.judge3("[蒸馏 q_20261211 · 源军师调研]", [CASE_SUPERSEDE[1]])
    assert dec == DEC_INSUFFICIENT
    assert score == 0.0 and pick is None


def test_empty_olds_is_disjoint_not_insufficient(matcher):
    """库里没有候选＝不存在覆写关系，这是明确的 disjoint。

    如果这里也报 insufficient，空库会刷满灰区，把真正的判不准淹掉。
    """
    dec, score, pick = matcher.judge3(CASE_SUPERSEDE[0], [])
    assert dec == DEC_DISJOINT
    assert score == 0.0 and pick is None


def test_all_olds_are_shells_is_insufficient(matcher):
    """旧句全是空壳＝旧侧无可比正文，属判不准，不是不重复。"""
    dec, _, _ = matcher.judge3(CASE_SUPERSEDE[0], ["[蒸馏 q_x]", "[MemEvo规则·]"])
    assert dec == DEC_INSUFFICIENT


def test_judge_bool_is_strict_projection_of_judge3(matcher):
    """judge 必须仍是 judge3 的布尔投影，老调用方行为一个字都不能变。

    只把 supersede 投影成 True：insufficient 与 disjoint 同样返回 False——
    这条不是妥协，是设计：覆写不可逆，判不准就必须放过。
    """
    for new, old in (CASE_SUPERSEDE, CASE_GRAY_NEG, CASE_GRAY_POS, CASE_DISJOINT):
        dec, _, _ = matcher.judge3(new, [old])
        got, _, _ = matcher.judge(new, [old])
        assert got == (dec == DEC_SUPERSEDE)


# ── 判定溯源闭环 ─────────────────────────────────────────────

def _write(path, rows):
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
    )


def _judgement(log_id, act="supersede", score=0.91):
    return {
        "log_id": log_id, "ts": "2026-12-11T10:00:00", "anchor_id": "a1",
        "agent_id": "doubao", "act": act, "score": score, "target": "e1",
        "reason": "", "new_head": "x", "outcome": "",
    }


def test_backfill_updates_outcome(tmp_path):
    p = tmp_path / "shadow.jsonl"
    _write(p, [_judgement("L1"), _judgement("L2", act="ignore", score=0.31)])

    assert shadow.backfill("L1", shadow.OUT_CONFIRMED, "旧句确实被取代", log=str(p))
    st = shadow.stats(log=str(p))
    assert st["records"] == 2
    assert st["outcomes"]["confirmed"] == 1
    assert st["outcomes"]["pending"] == 1
    assert st["backfilled"] == 1
    assert st["precision"] == 1.0

    # 回填是追加行，不重写原行：原文件行数必须增加而不是被覆盖
    lines = [l for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(lines) == 3
    assert json.loads(lines[0])["act"] == "supersede"


def test_backfill_rejected_lowers_precision(tmp_path):
    p = tmp_path / "shadow.jsonl"
    _write(p, [_judgement("L1"), _judgement("L2")])
    shadow.backfill("L1", shadow.OUT_CONFIRMED, log=str(p))
    shadow.backfill("L2", shadow.OUT_REJECTED, "旧句仍有效", log=str(p))
    st = shadow.stats(log=str(p))
    assert st["backfilled"] == 2
    assert st["precision"] == 0.5


def test_backfill_rejects_bad_outcome(tmp_path):
    p = tmp_path / "shadow.jsonl"
    _write(p, [_judgement("L1")])
    with pytest.raises(ValueError):
        shadow.backfill("L1", "maybe", log=str(p))


def test_backfill_missing_log_returns_false(tmp_path):
    assert shadow.backfill("L1", shadow.OUT_CONFIRMED, log=str(tmp_path / "nope.jsonl")) is False
    assert shadow.backfill("", shadow.OUT_CONFIRMED) is False


def test_legacy_rows_without_log_id_still_count(tmp_path):
    """升级前的历史行没有 log_id，统计口径不能因此丢账。"""
    p = tmp_path / "shadow.jsonl"
    _write(p, [{"ts": "2026-12-01T00:00:00", "anchor_id": "a1", "act": "supersede",
                "score": 0.9, "target": "e1", "reason": "", "new_head": "old"}])
    st = shadow.stats(log=str(p))
    assert st["records"] == 1
    assert st["supersede"] == 1
    assert st["backfilled"] == 0
    assert st["precision"] is None


def test_log_ids_are_unique():
    ids = {shadow._new_log_id() for _ in range(500)}
    assert len(ids) == 500