"""十类用户意图分类器回归：概率形状、确定性、拒识出口。

拒识口径：与全部 exemplar 的字面最大相似度为 0（无任何词面重合）时，
detail 标记 abstain=True；分类器本体不强行把短句归到首位类别。
"""

from __future__ import annotations

from liquid_loop.intent import userintent
from liquid_loop.intent.userintent import UserIntent


def test_classify_label_set_and_normalized_probabilities():
    probs = userintent.classify("继续")
    assert set(probs) == set(UserIntent)
    assert abs(sum(probs.values()) - 1.0) < 1e-9


def test_classify_is_deterministic():
    assert userintent.classify("落地") == userintent.classify("落地")


def test_detail_abstains_when_no_exemplar_overlap():
    detail = userintent.classify_detail("龘麤灪爨")
    assert detail["abstain"] is True
    assert detail["top_score"] == 0.0
    assert set(detail["probs"]) == set(UserIntent)
    assert detail["label"] in {u.value for u in UserIntent}


def test_detail_non_abstain_on_exemplar_like_phrase():
    detail = userintent.classify_detail("继续")
    assert detail["abstain"] is False
    assert detail["top_score"] > 0.0
    assert detail["label"] == UserIntent.CONTINUE.value
    assert detail["margin"] >= 0.0


def test_detail_keys_and_types():
    detail = userintent.classify_detail("帮我把全部跑完")
    assert set(detail) == {"label", "probs", "top_score", "margin", "abstain", "matched_phrase"}
    assert isinstance(detail["margin"], float)
    assert isinstance(detail["abstain"], bool)
    assert isinstance(detail["top_score"], float)


def test_prototype_similarity_keys_match_labels():
    sims = userintent.prototype_similarity("帮我看看这个报错")
    assert set(sims) == set(UserIntent)
    assert all(isinstance(v, float) for v in sims.values())
