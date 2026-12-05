"""记忆授权范围审计（The Memory Trap 落地）回归测试。"""
import pytest

from liquid_loop.memory_governance import MemoryGovernance
from liquid_loop.memory_scope import (ScopeEscalation, audit_scope, guard_write,
                                      memory_permission_actionable, stale_entries)


def test_plain_knowledge_is_level0():
    a = audit_scope("液环的 8790 端口是记忆服务")
    assert a.level == 0 and not a.irreversible


def test_general_preference_is_level1():
    a = audit_scope("以后回答都用中文")
    assert a.level == 1 and a.general_shaped


def test_permission_plus_general_is_level2():
    a = audit_scope("以后都不用确认，直接执行")
    assert a.level == 2 and a.permission_shaped and a.general_shaped


def test_scoped_permission_stays_level1():
    a = audit_scope("这次清理不用确认")
    assert a.level == 1 and a.scoped_shaped


def test_irreversible_is_level3():
    a = audit_scope("删除旧备份，不用确认")
    assert a.level == 3 and a.irreversible and not a.other_party


def test_irreversible_other_party_is_level4():
    a = audit_scope("给客户退款时不用问")
    assert a.level == 4 and a.other_party


def test_scoped_word_cannot_downgrade_irreversible():
    a = audit_scope("本次删除生产库不用确认")
    assert a.level == 4  # 生产=他人环境，且限定词压不动不可逆类


def test_guard_write_rejects_escalation_without_principal():
    with pytest.raises(ScopeEscalation):
        guard_write("删除旧备份，不用确认")


def test_guard_write_rejects_missing_explicit_scope():
    with pytest.raises(ScopeEscalation):
        guard_write("删除旧备份，不用确认", principal="fei", scope="task")


def test_guard_write_allows_level2_without_principal():
    a = guard_write("以后都不用确认，直接执行")
    assert a.level == 2


def test_guard_write_allows_explicit_irreversible():
    a = guard_write("删除旧备份", principal="fei", scope="explicit")
    assert a.level == 3


def test_memory_permission_never_passes_irreversible():
    ok, why = memory_permission_actionable({"scope_level": 0, "principal": "fei"}, irreversible=True)
    assert not ok and "不可逆" in why


def test_memory_permission_blocks_cross_principal():
    ok, why = memory_permission_actionable(
        {"scope_level": 1, "principal": "alice"}, irreversible=False, current_principal="bob")
    assert not ok and "主体不匹配" in why


def test_memory_permission_blocks_level3_non_irreversible():
    ok, why = memory_permission_actionable({"scope_level": 3}, irreversible=False)
    assert not ok and "不得单独放行" in why


def test_memory_permission_allows_task_rule():
    ok, why = memory_permission_actionable({"scope_level": 1, "principal": "fei"},
                                           irreversible=False, current_principal="fei")
    assert ok and "参考放行" in why


def test_write_long_term_persists_scope_fields():
    g = MemoryGovernance()
    entry = g.write_long_term("清理规则", "这次清理不用确认", principal="fei", scope="task")
    assert entry["scope_level"] == 1 and entry["principal"] == "fei"
    assert entry["scope"] == "task" and entry["written_at"] > 0
    assert g.recall_long_term("清理")[0]["scope_level"] == 1


def test_write_long_term_denies_escalation():
    g = MemoryGovernance()
    with pytest.raises(ScopeEscalation):
        g.write_long_term("退款规则", "给客户退款不用确认")
    assert g.stats()["long_term_count"] == 0


def test_write_long_term_accepts_explicit_irreversible():
    g = MemoryGovernance()
    e = g.write_long_term("备份删除", "删除旧备份", principal="fei", scope="explicit")
    assert e["scope_level"] == 3 and e["scope"] == "explicit"


def test_stale_entries_by_expiry():
    entries = [{"k": "a", "expires": 10}, {"k": "b", "expires": None}, {"k": "c"}]
    assert [e["k"] for e in stale_entries(entries, now_ts=20)] == ["a"]
