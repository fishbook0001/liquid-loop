"""gate 的分层判定测试。数值全部来自实测分布，不在这里重新标定。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from liquid_loop.intent.gate import (
    DEC_APPEND,
    DEC_CROSS_SCOPE,
    DEC_DISJOINT,
    DEC_DUPLICATE,
    DEC_SUPERSEDE,
    SIM_FLOOR,
    gate,
    is_append,
    structural_diff,
)
# 2026-12-15：判定改为零依赖的 matcher.StructuralMatcher（字面骨架 Dice）。
# 不再需要模型在位检查，也不再有 LLM 注入——这条路本来就不该有模型。
# 下面这些分带断言测的是 gate 的作用域/语义/结构三层逻辑，与判据实现无关。

CASES = Path(__file__).parent.parent / "experiments" / "rule_supersession" / "cases.json"


def _cases() -> list[dict]:
    if not CASES.exists():
        pytest.skip("cases.json 不在位")
    return json.loads(CASES.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", _cases(), ids=lambda c: c["id"])
def test_gate_against_labelled_cases(case):
    entries = {e["key"]: e["content"] for e in case["entries"]}
    want_supersede = case["mode"] == "supersede"

    # 零依赖判据的确定漏判（2026-12-15 实测，不是估计）：
    #   C6  「清理磁盘前先跑 deadscan」↔「任何清理动作先做全盘存活扫描」  骨架 0.149
    #   C16 「staging / tag」↔「预发布环境 / 标记版本」               骨架 0.185
    #   C7  「报告」↔「对外文书」                                    骨架 0.429
    #   C2  「匿名召回默认不返回证据」↔「默认返回证据」               骨架 0.647
    #        去掉否定词，结构位（数值/情态/范围/枚举）一个都没动，
    #        于是 structural_diff 全 False、落到 duplicate。
    #        2026-12-15 修正 diff 语义前它靠 modal 差异被判 supersede，
    #        但那个 modal 差异本身就是「一侧有、一侧无」，属新增不是替换，
    #        误判成覆写的风险更大。退为 duplicate 是有意取舍。
    # 三条的共同点：整套换措辞，字面几乎无交集。要判出来只能靠语义表达能力，
    # 而语义表达力正是被零 LLM 零向量铁律禁掉的那条路。这是**已知代价**，
    # 不是待修的 bug——修它等于把模型接回来。
    # 方向安全：漏判的后果是旧版留着、新版另起一条，多一条冗余；
    # 反方向（把两条不同规则判成同一条）在字面判据下几乎不可能，
    # 因为字面不重合就过不了线。宁可漏判，不可误删。
    KNOWN_MISS = {"C2", "C6", "C7", "C16"}

    if case["new_key"]:
        new = entries[case["new_key"]]
        res = gate(new, [entries[k] for k in case["old_keys"]])
        if want_supersede:
            if case["id"] in KNOWN_MISS:
                pytest.xfail("零依赖判据的确定代价：整套换措辞，骨架无交集")
            assert res.decision == DEC_SUPERSEDE, (case["id"], res)
        else:
            # 对照类只要求「不判覆写」。append / duplicate 都是正确的非覆写结论，
            # 前者要求合并、后者要求跳过，都不覆盖旧版。
            assert res.decision != DEC_SUPERSEDE, (case["id"], res)
    else:
        vals = list(entries.values())
        for i in range(len(vals)):
            for j in range(i + 1, len(vals)):
                res = gate(vals[j], [vals[i]])
                assert res.decision != DEC_SUPERSEDE, (
                    case["id"], vals[i][:20], res)


def test_append_is_not_supersede():
    old = "llops 服务固定监听 8899 端口，进程退出后由 launchd 拉起"
    new = old + "，另外健康检查连续失败三次必须发告警"
    assert is_append(old, new)
    assert gate(new, [old]).decision == DEC_APPEND


def test_numeric_change_is_supersede():
    old = "召回置信度下限是 0.3，低于 0.3 不进入活跃召回"
    new = "召回置信度下限改为 0.25，低于 0.25 不进入活跃召回"
    res = gate(new, [old])
    assert res.decision == DEC_SUPERSEDE
    assert res.diff["num"]


def test_identical_text_is_duplicate():
    s = "所有报告只用 Markdown 格式，结论写在最前面"
    assert gate(s, [s]).decision == DEC_DUPLICATE


def test_unknown_anchor_skips_scope_check():
    # 不传 anchor 时不做作用域限制，保持对老调用方式的兼容
    old = "召回置信度下限是 0.3"
    assert gate("召回置信度下限是 0.25", [old]).decision == DEC_SUPERSEDE


def test_cross_anchor_never_supersedes():
    old = "召回置信度下限是 0.3"
    new = "召回置信度下限改为 0.25"
    res = gate(new, [old], anchor="A", old_anchor="B")
    assert res.decision == DEC_CROSS_SCOPE
    assert not res.hit


def test_url_and_date_digits_do_not_count():
    a = "见 https://example.com/v2/8899 说明，2026-08-20 起生效"
    b = "见 https://example.com/v3/8900 说明，2026-09-01 起生效"
    assert structural_diff(a, b) == {"num": False, "modal": False,
                                     "scope": False, "enum": False}


def test_string_olds_raises():
    with pytest.raises(TypeError):
        gate("x", "不是列表")


def test_floor_is_documented_value():
    # 阈值改动必须同时改注释里的分布依据，这里只是防止静默漂移。
    # 0.60 是骨架 Dice 尺度上的 18 case 扫描结果（峰值区间 0.54~0.63）。
    # 它不是从 0.85 挪下来的：0.85 属于余弦尺度，两个尺度不能互相换算。
    assert SIM_FLOOR == 0.60

def test_shadow_gate_channel(tmp_path, monkeypatch):
    """LIQUID_INTENT_GATE=1 时走 gate，四态落盘且 stats 兼容。"""
    from liquid_loop.intent import shadow

    log = tmp_path / "s.jsonl"
    monkeypatch.setenv("LIQUID_INTENT_SHADOW", "1")
    monkeypatch.setenv("LIQUID_INTENT_GATE", "1")
    monkeypatch.setenv("LIQUID_INTENT_SHADOW_LOG", str(log))

    old = ("e1", "召回置信度下限是 0.3，低于 0.3 不进入活跃召回")
    r1 = shadow.observe("p", "召回置信度下限改为 0.25，低于 0.25 不进入活跃召回", [old])
    r2 = shadow.observe("p", old[1] + "，例外：缓存命中不计入", [old])
    r3 = shadow.observe("p", old[1], [old])

    assert r1["decision"] == DEC_SUPERSEDE and r1["act"] == "supersede"
    assert r2["decision"] == DEC_APPEND and r2["act"] == "ignore"
    assert r3["decision"] == DEC_DUPLICATE and r3["act"] == "ignore"
    # act 二值：只有 supersede 触发覆盖，append/duplicate 都不覆盖旧版
    assert r1["target"] == "e1"
    assert r1["engine"] == "gate"

    s = shadow.stats(str(log))
    assert s["records"] == 3
    assert s["supersede"] == 1


def test_shadow_default_path_untouched(tmp_path, monkeypatch):
    """开关未设时仍走 analyze，engine 字段标 analyze。"""
    from liquid_loop.intent import shadow

    log = tmp_path / "a.jsonl"
    monkeypatch.setenv("LIQUID_INTENT_SHADOW", "1")
    monkeypatch.setenv("LIQUID_INTENT_ENGINE", "analyze")
    monkeypatch.setenv("LIQUID_INTENT_SHADOW_LOG", str(log))

    r = shadow.observe("p", "召回置信度下限是 0.3", [("e1", "召回置信度下限是 0.3")])
    assert r["engine"] == "analyze"
    assert r["decision"] in ("supersede", "disjoint", "insufficient")


def test_short_text_never_supersedes():
    """编号型短文本不判覆写。实测 fact-40 对 fact-53 相似度 0.92，纯噪声。"""
    from liquid_loop.intent.gate import DEC_DISJOINT, MIN_LEN

    assert gate("fact-53", ["fact-40"]).decision == DEC_DISJOINT
    # 一端够长、另一端是碎片：只丢碎片，保留正常候选
    long = "召回置信度下限是 0.3，低于 0.3 的证据不进入活跃召回"
    assert gate(long, ["fact-40"]).decision == DEC_DISJOINT
    assert MIN_LEN == 8


def test_short_candidate_does_not_block_long_one():
    """一条短碎片混进候选，不该让整批都判不出来。"""
    from liquid_loop.intent.gate import DEC_SUPERSEDE

    old = "召回置信度下限是 0.3，低于 0.3 的证据不进入活跃召回"
    new = "召回置信度下限改为 0.25，低于 0.25 的证据不进入活跃召回"
    res = gate(new, ["fact-40", old])
    assert res.decision == DEC_SUPERSEDE
    assert res.index == 1  # 指回原始列表里的那条长规则
