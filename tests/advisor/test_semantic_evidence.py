"""Retrieval-only properties, independent of any evaluation corpus."""

from frametrace.advisor.semantic import _decode, _evidence


def test_subject_and_action_receive_more_weight_than_a_domain_name():
    ids = ("plant_scale", "film_throughput")
    # Synthetic descriptions deliberately share words across both actions.
    docs = ("检查服务", "检查服务")
    isolated = _evidence("单位", ids, docs)
    together = _evidence("单位  图纸", ids, docs)
    assert together[0] > isolated[0] > isolated[1]
    assert together[1] == 0
    assert _evidence("ＴＯＫＥＮ 速率", ids, docs) == _evidence("token速率", ids, docs)


def test_prior_only_changes_order_not_similarity_or_authority():
    ids = ("a", "b", "c", "d")
    raw = [[0, 0.721], [1, 0.683], [2, 0.43], [3, 0.32]]
    result = _decode(raw, ids, [0, 0.06, 0, 0])
    assert result[0] == {"id": "b", "similarity": 0.683}
    assert result[1] == {"id": "a", "similarity": 0.721}
    assert len(result) == 4


def test_catalog_has_one_distinct_business_purpose_per_action():
    from frametrace.advisor.catalog import registry
    from frametrace.advisor.semantic import _INTENT

    assert _INTENT.keys() == registry().keys()
    assert all(text.strip() for text in _INTENT.values())
    assert len(set(_INTENT.values())) == len(_INTENT)
