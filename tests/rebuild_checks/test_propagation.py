from copy import deepcopy

import pytest

from frametrace.production import fingerprint
from frametrace.rebuild_checks import examples, run


def test_model_invalidates_pose_camera_and_course_but_not_font():
    data = examples()[121]
    r = run(121, data)
    assert set(r["batch"]) == set("ABCDE") and r["preserved"] == 1
    assert r["impacted_projects"] == ["factory", "film", "lesson"]
    assert r["estimate"]["machine_ms"] == 4000 and not r["submit_allowed"]
    assert r["rollback_sha256"] == fingerprint(data["before"])
    assert next(c for c in r["delta"] if c["id"] == "C")["upstream"] == ["B"]
    assert run(121, dict(data, after=deepcopy(data["before"])))["delta"] == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("enabled", False),
        ("locked", True),
        ("project", "tenantB"),
        ("write", ["other"]),
        ("edition", "preview"),
    ],
)
def test_disabling_or_reassigning_is_not_a_cache_hit(field, value):
    d = examples()[121]
    d["after"][0][field] = value
    r = run(121, d)
    assert not r["batch"] and r["state"] == "blocked" and r["estimate"]["partial"]


def test_reordering_dependencies_parent_digest_and_missing_chunks():
    d = examples()[121]
    d["after"] = deepcopy(d["before"])
    d["after"][3]["inputs"].reverse()
    assert run(121, d)["batch"] == ["C"]
    for links in (["C"], ["C", "A"], ["deleted"], ["A", "A"]):
        d["after"][1]["inputs"] = links
        with pytest.raises(ValueError):
            run(121, d)


def test_iterative_rebuild_on_deep_chain():
    d = examples()[121]
    rows = []
    for i in range(5000):
        rows.append(
            dict(d["before"][0], id=f"M{i}", inputs=[] if not i else [f"M{i - 1}"])
        )
    d["before"] = rows
    d["after"] = [d["after"][0] | {"id": "M0"}, *rows[1:]]
    r = run(121, d)
    assert r["batch"][-1] == "M4999" and len(r["batch"]) == 5000
