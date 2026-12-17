"""exemplar 短语注册表：晋级/降级/退出状态机、快照回滚、静态基线回落。

口径对齐 docs/intent_evolution_closed_loop_20261218.md：
- pending 不推定 confirmed；频次不等于正确；
- provisional / retired 短语不参与打分；
- 注册表损坏或禁用时回落静态 EXEMPLARS 基线，不抛异常。
"""

from __future__ import annotations

import pytest

from liquid_loop.intent import exemplar_registry as reg
from liquid_loop.intent import userintent
from liquid_loop.intent.userintent import UserIntent


@pytest.fixture
def registry_paths(tmp_path):
    return {
        "registry": tmp_path / "registry.json",
        "outcome_log": tmp_path / "outcomes.jsonl",
    }


def _confirmed(reg_path, log_path, phrase, margin=0.5):
    return reg.record_turn(
        label=UserIntent.CONTINUE.value,
        matched_phrase=phrase,
        margin=margin,
        probs={UserIntent.CONTINUE.value: 1.0},
        top_score=1.0,
        outcome=reg.CONFIRMED,
        path=reg_path,
        outcome_log=log_path,
    )


def _corrected(reg_path, log_path, phrase):
    return reg.record_turn(
        label=UserIntent.CONTINUE.value,
        matched_phrase=phrase,
        margin=0.05,
        probs={UserIntent.CONTINUE.value: 0.2},
        top_score=0.2,
        outcome=reg.CORRECTED,
        path=reg_path,
        outcome_log=log_path,
    )


def test_promote_after_confirmed_count_and_margin(registry_paths):
    entry = reg.add_entry(UserIntent.CONTINUE, "接着推进", source="observed",
                          path=registry_paths["registry"])
    assert entry["status"] == reg.PROVISIONAL

    for _ in range(reg.PROMOTE_MIN_CONFIRMED):
        _confirmed(registry_paths["registry"], registry_paths["outcome_log"], "接着推进")

    snap = reg.load(registry_paths["registry"])
    saved = next(e for e in snap["entries"] if e["phrase"] == "接着推进")
    assert saved["status"] == reg.STABLE
    assert saved["confirmed"] == reg.PROMOTE_MIN_CONFIRMED
    assert "接着推进" in reg.stable_phrases(UserIntent.CONTINUE, snap)


def test_corrected_demotes_then_retires(registry_paths):
    entry = reg.add_entry(UserIntent.CONTINUE, "继续往下走", source="manual",
                          path=registry_paths["registry"])
    assert entry["status"] == reg.STABLE

    _corrected(registry_paths["registry"], registry_paths["outcome_log"], "继续往下走")
    snap = reg.load(registry_paths["registry"])
    saved = next(e for e in snap["entries"] if e["phrase"] == "继续往下走")
    assert saved["status"] == reg.PROVISIONAL

    _corrected(registry_paths["registry"], registry_paths["outcome_log"], "继续往下走")
    snap = reg.load(registry_paths["registry"])
    saved = next(e for e in snap["entries"] if e["phrase"] == "继续往下走")
    assert saved["status"] == reg.RETIRED
    assert "继续往下走" not in reg.stable_phrases(UserIntent.CONTINUE, snap)


def test_provisional_and_retired_excluded_from_stable(registry_paths):
    reg.add_entry(UserIntent.QUERY, "临时问法", source="observed", path=registry_paths["registry"])
    snap = reg.load(registry_paths["registry"])
    phrases = reg.stable_phrases(UserIntent.QUERY, snap)
    assert "临时问法" not in phrases
    # 静态基线短语始终在候选集
    static = userintent.EXEMPLARS[UserIntent.QUERY]
    assert set(static).issubset(set(phrases))


def test_pending_does_not_increment_confirmed(registry_paths):
    reg.add_entry(UserIntent.QUERY, "待观察问法", source="observed", path=registry_paths["registry"])
    reg.record_turn(
        label=UserIntent.QUERY.value, matched_phrase="待观察问法", margin=0.2,
        probs={}, outcome=reg.PENDING, path=registry_paths["registry"],
        outcome_log=registry_paths["outcome_log"],
    )
    snap = reg.load(registry_paths["registry"])
    saved = next(e for e in snap["entries"] if e["phrase"] == "待观察问法")
    assert saved["confirmed"] == 0
    assert saved["last_outcome"] == ""


def test_corrupt_registry_falls_back_to_static(registry_paths):
    registry_paths["registry"].write_text("{not json", encoding="utf-8")
    snap = reg.load(registry_paths["registry"])
    assert snap["entries"] == []
    phrases = reg.stable_phrases(UserIntent.CONTINUE, snap)
    assert phrases == tuple(userintent.EXEMPLARS[UserIntent.CONTINUE])


def test_snapshot_save_and_restore_version(registry_paths):
    reg.add_entry(UserIntent.RESET, "先停一下", source="manual", path=registry_paths["registry"])
    snap_v1 = reg.load(registry_paths["registry"])
    assert reg.save(snap_v1, registry_paths["registry"])

    reg.add_entry(UserIntent.RESET, "撤回这条", source="manual", path=registry_paths["registry"])
    snap_v2 = reg.load(registry_paths["registry"])
    assert any(e["phrase"] == "撤回这条" for e in snap_v2["entries"])

    assert reg.restore(1, registry_paths["registry"])
    restored = reg.load(registry_paths["registry"])
    assert all(e["phrase"] != "撤回这条" for e in restored["entries"])


def test_empty_matched_phrase_does_not_create_entry(registry_paths):
    row = reg.record_turn(
        label="", matched_phrase="", margin=0.0, probs={},
        outcome=reg.CONFIRMED, path=registry_paths["registry"],
        outcome_log=registry_paths["outcome_log"],
    )
    assert row["matched_phrase"] == ""
    snap = reg.load(registry_paths["registry"])
    assert snap["entries"] == []


def test_disabled_registry_uses_static_baseline(registry_paths, monkeypatch):
    monkeypatch.setenv("LIQUID_INTENT_REGISTRY_DISABLE", "1")
    reg.add_entry(UserIntent.CONTINUE, "禁用态短语", source="manual",
                  path=registry_paths["registry"])
    snap = reg.load(registry_paths["registry"])
    assert snap["entries"] == []
    phrases = reg.stable_phrases(UserIntent.CONTINUE, snap)
    assert "禁用态短语" not in phrases


def test_classify_detail_exposes_matched_phrase():
    detail = userintent.classify_detail("继续")
    assert detail["matched_phrase"]  # 命中 CONTINUE 基线短语
    abstain = userintent.classify_detail("龘麤灪爨")
    assert abstain["matched_phrase"] == ""


def test_outcome_log_is_separate_from_shadow_module():
    # 注册表模块不得导入记忆覆写影子层；两流分文件分口径。
    import inspect

    source = inspect.getsource(reg)
    import_lines = [ln for ln in source.splitlines() if ln.strip().startswith(("import ", "from "))]
    assert not any("shadow" in ln for ln in import_lines)
