from copy import deepcopy
from fractions import Fraction

import pytest

from frametrace.power_review import examples, run
from frametrace.power_review.edit import frame_sources


def operation():
    d = examples()[38]
    d["operations"] = [
        {
            "kind": "linked",
            "members": [
                {"track": "t0", "clip": "t0c0"},
                {"track": "t2", "clip": "t2c0"},
            ],
            "change": {"kind": "trim", "delta": 1, "ripple": True},
        }
    ]
    d["readback"] = [47, 55]
    return d


def test_linked_fades_random_access_and_undo():
    d = operation()
    d["document"]["fps"] = "30000/1001"
    result = run(38, d)
    assert result["document"]["tracks"][7] == d["document"]["tracks"][7]
    frames = result["frames"]
    assert [len(f["tracks"]["t2"]) for f in frames] == [1, 2, 2, 2, 2, 2, 2, 1]
    assert frames[1]["tracks"]["t2"][1]["source"] == "13/2"
    for f in frames:
        assert sum(Fraction(l["weight"]) for l in f["tracks"]["t0"]) == 1
        assert f["tracks"]["t0"][0]["weight"] == f["tracks"]["t2"][0]["weight"]
    assert frames[0]["samples"][1] == frames[1]["samples"][0]
    reverse = run(38, {k: result[k] for k in ("document", "undo")})
    assert reverse["document"] == d["document"]
    assert frame_sources(reverse["document"], 47, 55) == frame_sources(
        d["document"], 47, 55
    )


@pytest.mark.parametrize(
    "issue", ["ancestor", "locked", "zone", "right", "extra", "duplicate", "overflow"]
)
def test_all_or_none(issue):
    d = operation()
    op = d["operations"][0]
    tracks = d["document"]["tracks"]
    if issue == "ancestor":
        tracks[0]["locked"] = True
    if issue == "locked":
        tracks[2]["locked"] = True
    if issue == "zone":
        tracks[2]["locks"] = [[94, 96]]
    if issue == "right":
        tracks[2]["clips"][0]["source_frames"] = 34
    if issue == "extra":
        op["change"]["track"] = "t1"
    if issue == "duplicate":
        op["members"].append(op["members"][0])
    if issue == "overflow":
        d["readback"] = [0, 241]
    before = deepcopy(d)
    with pytest.raises(ValueError):
        run(38, d)
    assert before == d
