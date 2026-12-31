import base64
import json
from copy import deepcopy

import pytest

from frametrace.advisor.cases_core import digest
from frametrace.power_review.common import pcm
from frametrace.voice_checks import _b64, _fixture, examples, run


def case(n):
    return examples()[n]


@pytest.mark.parametrize("n", sorted(examples()))
def test_read_only(n):
    d = case(n)
    before = deepcopy(d)
    out = run(n, d)
    assert (
        json.loads(json.dumps(out, allow_nan=False))["independent_acceptance"] is False
    )
    assert d == before
    with pytest.raises(ValueError):
        run(n, {**d, "unexpected": True})


def test_113_choose_and_fallback():
    d = case(113)
    a = run(113, d)
    cue = d["cues"][0]
    assert a["manifest"][0]["batch"] == "B1" and a["mix_hash"] != a["original_hash"]
    cue["choose"] = cue["original"]
    b = run(113, d)
    assert b["manifest"][0]["fallback"] and b["mix_hash"] == a["original_hash"]
    cue["line"] = "new"
    with pytest.raises(ValueError):
        run(113, d)


def test_114_exact_samples():
    d = case(114)
    out = run(114, d)
    for i, f in enumerate(out["artifacts"]):
        raw, rate = pcm(f["base64"])
        assert (
            rate == 48000 and raw == pcm(d["assets"]["takes"][i]["wave"])[0][1400:2400]
        )
    d["cues"][0]["end"] = 1450
    with pytest.raises(ValueError):
        run(114, d)


def test_115_revocation():
    d = case(115)
    assert not run(115, d)["identity_verified"]
    for field, bad in [
        ("revoked", True),
        ("start", "2026-12-12"),
        ("speaker", "B"),
        ("uses", ["other"]),
        ("sites", ["B"]),
    ]:
        a = deepcopy(d)
        a["grants"][0][field] = bad
        with pytest.raises(ValueError):
            run(115, a)
    d["takes"][0]["wave"] = d["takes"][1]["wave"]
    with pytest.raises(ValueError):
        run(115, d)


def test_116_terms():
    d = case(116)
    r = run(116, d)
    assert "百分之九十五点五" in r["lines"][0]["spoken"]
    d.update(
        approved_revision=r["revision"],
        overrides=[
            {"id": "A", "reviewer": "reviewer", "term": "CaF₂", "reading": "氟化钙矿物"}
        ],
    )
    out = run(116, d)
    assert out["state"] == "blocked" and out["lines"][0]["spoken"].startswith(
        "氟化钙矿物"
    )
    for industry, line, value in [
        ("power", "3 MWh", "三 兆瓦时"),
        ("bank", "银行行长", "银行行长"),
    ]:
        assert (
            run(
                116,
                {
                    "industry": industry,
                    "lines": [{"id": "x", "script": line}],
                    "overrides": [],
                },
            )["lines"][0]["spoken"]
            == value
        )


def test_117_warp():
    d = case(117)
    d["anchors"].append({"word_index": 1, "sample": 30000})
    r = run(117, d)
    assert r["words"][0]["samples"][0] == 4800 and r["words"][1]["samples"] == [
        30000,
        39600,
    ]
    assert b"00:00:00,100 --> 00:00:00,825" in base64.b64decode(
        r["artifacts"][0]["base64"]
    )
    d["anchors"][1]["sample"] = 2400
    with pytest.raises(ValueError):
        run(117, d)


def test_118_phase():
    d = case(118)
    assert run(118, d)["windows"][0]["lr_correlation"] == 1
    raw = _fixture(1000, True)
    d["patches"][0]["wave"] = _b64(
        raw.replace(b"\x08\x04\x08\x04", b"\x08\x04\xf8\xfb")
    )
    out = run(118, d)
    assert out["state"] == "blocked" and out["windows"][0]["lr_correlation"] == -1
    d["patches"] *= 2
    with pytest.raises(ValueError):
        run(118, d)


def test_119_extend_handles():
    d = case(119)
    out = run(119, d)
    assert [r["shift"] for r in out["options"]] == [1, 1, 0]
    assert len(out["artifacts"]) == 3
    d["handles"] = 0
    assert len(run(119, d)["artifacts"]) == 2


def test_120_scope():
    d = case(120)
    d["projects"][1]["uses"].append(
        {
            "id": "L2",
            "speaker": "other",
            "grant": "G",
            "file": digest("unrelated"),
            "review": True,
        }
    )
    r = run(120, d)
    assert len(r["affected"]) == 2 and len(r["blocked_files"]) == 4
    assert r["projects"][1]["uses"][1]["review"]
    assert all(
        p["exports"][0]["frozen"] and not p["uses"][0]["review"] for p in r["projects"]
    )
    d["speaker"] = "missing"
    with pytest.raises(ValueError):
        run(120, d)


def test_129_onset():
    d = case(129)
    assert run(129, d)["segments"][0]["onset_sample"] == 1440
    d["segments"][0].update(start=0, end=1440)
    assert run(129, d)["state"] == "blocked"


def test_135_coverage():
    d = case(135)
    assert run(135, d)["state"] == "review"
    del d["decoders"][1]["chapters"][0]["audio_end_sample"]
    assert run(135, d)["state"] == "blocked"
    d["decoders"][1]["engine"] = d["decoders"][0]["engine"]
    with pytest.raises(ValueError):
        run(135, d)


def test_174_blind_and_stale():
    d = case(174)
    result = run(174, d)
    assert result["winner"] is None
    d["reviews"] = [
        {
            "reviewer": name,
            "revision": result["revision"],
            "scores": [
                {"id": "A", "errors": 1, "natural": 5, "clarity": 5},
                {"id": "B", "errors": 0, "natural": 5, "clarity": 5},
            ],
        }
        for name in ("r1", "r2")
    ]
    assert run(174, d)["winner"] == "B"
    d["candidates"][0]["wave"] = _b64(_fixture(1480))
    with pytest.raises(ValueError):
        run(174, d)


def test_120_transitive_order_independent():
    d = case(120)
    a, b = d["projects"]
    a["uses"][0].update(speaker="new", file=b["exports"][0]["file"])
    result = run(120, d)
    assert not result["projects"][0]["uses"][0]["review"]
    assert result["projects"][0]["exports"][0]["frozen"]
    d["projects"].reverse()
    assert run(120, d)["blocked_files"] == result["blocked_files"]


def test_174_revision_includes_license():
    d = case(174)
    before = run(174, d)
    d["candidates"][0]["license"] = "new"
    assert run(174, d)["revision"] != before["revision"]
