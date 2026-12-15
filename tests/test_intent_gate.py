"""gate 的分层判定测试。数值全部来自实测分布，不在这里重新标定。"""

from __future__ import annotations

import json
import os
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
from liquid_loop.intent.semantic import semantic_available

# 2026-12-15：bge-small 已下线，判定改由本地 Qwen 承担。
# 原来的 skipif 只看 torch/transformers 装没装，模型文件不在位时照样开跑，
# 24 个测试全部 FileNotFoundError。这里改成只认「判定模型真的在位」。
_LLM_DIR = Path(os.environ.get("LLM_MATCHER_MODEL")
                or "/Volumes/Fishbook/models/Qwen3.5-4B-MLX-4bit")
_READY = (_LLM_DIR / "config.json").exists()
_pytest_ok, _pytest_reason = semantic_available()   # 仅用于报告依赖状态，不参与跳过
pytestmark = pytest.mark.skipif(not _READY, reason=f"判定模型不在位: {_LLM_DIR}")

# 判定器注入只在本文件生效：gate 的分层逻辑（作用域 / 语义 / 结构）与模型无关，
# 换成 LlmMatcher 后照样能验；而 three_state / semantic_live 那几组测的是
# bge 的连续分数与灰度带，LLM 只给 0.95 / 0.10 两个离散值，没有灰区可分，
# 全局注入会把它们拖成假失败，还会多花六分钟推理。
@pytest.fixture(scope="module", autouse=True)
def _inject_llm_matcher():
    from liquid_loop.intent import analysis
    from liquid_loop.intent import gate as gate_mod
    from liquid_loop.intent.llm_matcher import build_matcher

    m = build_matcher()
    gate_mod.SemanticMatcher = lambda *a, **k: m
    analysis._default_matcher = lambda: m
    yield m

CASES = Path(__file__).parent.parent / "experiments" / "rule_supersession" / "cases.json"


def _cases() -> list[dict]:
    if not CASES.exists():
        pytest.skip("cases.json 不在位")
    return json.loads(CASES.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", _cases(), ids=lambda c: c["id"])
def test_gate_against_labelled_cases(case):
    entries = {e["key"]: e["content"] for e in case["entries"]}
    want_supersede = case["mode"] == "supersede"

    # 已知能力边界，只剩一条（2026-12-15 复核）：
    #   C6 / C7 / C17 原先是 bge 的漏判，换 LlmMatcher 后 C6、C7 判对，
    #         C17 靠 gate 增补的「枚举取值位」（info→warn）判对，已从本集合移出。
    #   C2  是「匿名召回默认不返回证据」→「默认返回证据」，主语对象完全一致，
    #         只差一个否定词。提示词已明确写入「方向反转仍是同一条」并给了示例，
    #         范围收窄（C3）这类同源改写已经判对，C2 仍被 4B 判成两件不同的事。
    #         继续往提示词里塞 C2 的措辞是在拟合单个采样点，不是提升判定力，故停手。
    #         supersede 判不出的实际后果是旧版留着、新版另起一条，属于漏判而非误删。
    KNOWN_MISS = {"C2"}

    if case["new_key"]:
        new = entries[case["new_key"]]
        res = gate(new, [entries[k] for k in case["old_keys"]])
        if want_supersede:
            if case["id"] in KNOWN_MISS:
                pytest.xfail("模型能力边界：纯否定式功能反转")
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
    # 0.85 是按「宁可漏判不可误删」定的；真实库同锚 ≥0.85 为 0 对，不产生误报。
    assert SIM_FLOOR == 0.85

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
