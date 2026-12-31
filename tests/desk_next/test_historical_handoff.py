"""New cross-component oracles. These checks do not constitute external review."""

import base64
import io
import zipfile
from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from itertools import product

import pytest

from frametrace.review_lab import group


def case(n):
    return group(n).examples()[n]


def review(n, d):
    r = group(n).run(n, d)
    assert not r["independent_acceptance"]
    return r


def test_T010_recheck_receipt_and_lock():
    d = case(42)
    for change in (
        {"revoked": True},
        {"revision": 5},
        {"actor": "X"},
        {"role": "student"},
        {"operations": []},
        {"until": d["at"]},
    ):
        assert (
            review(42, dict(d, recheck={**d["grant"], **change}))["state"] == "denied"
        )
    edit = case(38)
    original = deepcopy(edit["document"])
    edit["document"]["tracks"][2]["locked"] = True
    with pytest.raises(ValueError):
        review(38, edit)
    assert edit["document"]["tracks"][0] == original["tracks"][0]


def test_T028_stable_refs():
    for missing in ["track", "clip"]:
        d = case(38)
        d["operations"][-1][missing] = "orphan"
        with pytest.raises(ValueError):
            review(38, d)
    d = case(38)
    d["document"]["tracks"][0]["parent"] = "orphan"
    with pytest.raises(ValueError):
        review(38, d)
    d = case(38)
    d["document"]["tracks"][1]["clips"][0]["id"] = "t0c0"
    with pytest.raises(ValueError):
        review(38, d)


def test_T041_page_box_revision():
    d = case(41)
    r = review(41, d)
    issue = r["issues"][0]
    hit = issue["candidates"][0]
    assert (
        hit["confidence"] == d["lines"][0]["confidence"]
        and hit["box"] == d["lines"][0]["box"]
    )
    d["decisions"] = {
        "A1": {
            "location": "L1",
            "box": hit["box"],
            "engine": "pdf",
            "until": d["document"]["until"],
            "reviewer": "desk",
            "reason": "原表",
            "fingerprint": issue["fingerprint"],
        }
    }
    current = review(41, d)
    assert (
        current["anchors"][0]["frame"] == 35
        and current["anchors"][0]["input"] == issue["fingerprint"]
    )
    d["lines"][0]["multiple"] = True
    assert not review(41, d)["anchors"]


def test_T048_wrong_customer_page_unit_and_missing_ocr():
    for change in [
        {"customer": "Z"},
        {"page": 2},
        {"line": "2000 kWh"},
        {"revision": "r4"},
    ]:
        d = case(41)
        d["citations"][0].update(change)
        assert not review(41, d)["anchors"]
    d = case(41)
    d["lines"][0].update(ocr=None, confidence=1)
    assert not review(41, d)["anchors"]


def test_T045_lock_or_old_provenance():
    for layer in ("S2.frame", "S2.voice", "S2.caption", "S2.quiz", "formula"):
        d = case(35)
        d["locked"].append(layer)
        r = review(35, d)
        assert r["state"] == "blocked" and not r["artifacts"]
    d = case(35)
    d["courses"][2]["original"] = "b" * 64
    with pytest.raises(ValueError):
        review(35, d)


def test_T050_minimal_propagation():
    for capacity in [3, 4, 5, 6, 7]:
        d = case(35)
        d["next_cold_kw_k"] = capacity
        r = review(35, d)
        acts = {a["id"]: a for a in r["impact"]}
        assert {k for k, v in acts.items() if v["state"] == "keep"} == {
            "S1.voice",
            "S1.frame",
        }
        assert {k for k, v in acts.items() if "S2.script" in v["causes"]} == {
            "S2.voice",
            "S2.caption",
        }
        assert acts["S2.quiz"]["causes"] == ["formula"]


def test_T101_select_courses_independently():
    for picks in product((False, True), repeat=3):
        d = case(35)
        for i, c in enumerate(d["courses"]):
            c["adopt"] = picks[i]
        r = review(35, d)
        restored = review(35, dict(d, action="restore"))
        for c in d["courses"]:
            k = c["id"]
            course = r["courses"][k]
            base = restored["courses"][k]
            assert (course["revision"] != base["revision"]) == c["adopt"]
            assert (
                course["first"] == base["first"] and base["revision"] == c["original"]
            )


def test_T122_dissolve_range_in_slow_motion():
    for size in (4, 6, 8):
        d = case(38)
        d["document"]["tracks"][2]["clips"][1]["dissolve"] = size
        d["operations"] = d["operations"][1:]
        r = review(38, d)
        a, b = r["patches"]["t2"]["segments"]
        assert (
            a["frames"] == [0, 50 + size // 2]
            and a["samples"][1] == a["frames"][1] * 1600
        )
        assert a["samples"][1] == b["samples"][0]
        assert next(c for c in r["preview"] if c["track"] == "t2")["source"] == "18"


def test_T130_as_of_frame():
    d = case(43)
    d["times"] = [f"2024-03-02T00:02:{i:02}+08:00" for i in (0, 20, 40, 59)] + [d["at"]]
    r = review(43, d)
    assert [x["state"] for x in r["frames"]] == ["待确认"] * 4 + ["已受理"]


def test_T137_chapter_and_appendix():
    d = case(36)
    d["chapters"][1]["append_to"] = "C1"
    r = review(36, d)
    a, b = r["chapters"]
    assert b["append_to"] == a["id"] and a["end_frame"] == b["start_frame"]
    assert Fraction(b["voice_end_s"]) <= Fraction(b["end_frame"], 1) / Fraction(
        d["fps"]
    )
    d["chapters"][1]["append_to"] = "C2"
    with pytest.raises(ValueError):
        review(36, d)


def test_T138_offline_navigation_and_manifest():
    d = case(40)
    d["chapters"] += [
        dict(d["chapters"][0], id=f"C{k}", return_to=1) for k in range(2, 7)
    ]
    r = review(40, d)
    with zipfile.ZipFile(
        io.BytesIO(base64.b64decode(r["artifacts"][1]["base64"]))
    ) as f:
        html = f.read("index.html").decode()
        assert html.count("返回第 1 章") == 5 and all(
            f'href="#c{i}"' in html for i in range(1, 7)
        )
        assert "https:" not in html and "http:" not in html
        assert all(
            sha256(f.read(k)).hexdigest() == v
            for k, v in r["course"]["members"].items()
        )


def test_T164_full_reread_only():
    d = case(47)
    first = d["pages"][0]
    original = first["events"][0]
    first["next"] = "p2"
    assert review(47, d)["candidate"] is None
    new = dict(original, version=2, asset="f" * 64)
    d["pages"].append({"cursor": "p2", "next": None, "events": [new, original]})
    r = review(47, d)
    assert (
        r["duplicates"] == 1 and r["candidate"] == new["asset"] and not r["delivered"]
    )
    d["pages"][1]["events"].append(dict(new, asset="a" * 64))
    with pytest.raises(ValueError):
        review(47, d)


def test_T064_uncertainty_confusion_matrix():
    from collections import Counter
    from decimal import Decimal

    from frametrace.production import fingerprint

    # Independent integer-micron oracle at both tolerance edges.
    counts = Counter()
    for microns in range(19970, 20081):
        d = case(30)
        x = Decimal(microns) / 1000
        d["measurement"]["readings"][0]["measured_mm"] = float(x)
        cert = d["certificates"][0]
        cert["document"]["readings"] = deepcopy(d["measurement"]["readings"])
        cert["sha256"] = fingerprint(cert["document"])
        r = review(30, d)
        counts[(20010 <= microns <= 20040, r["ready_for_review"])] += 1
        assert not r["manufacturing_approved"]
    assert counts == {(True, True): 31, (False, False): 80}


def test_T055_unsupported_expert_review():
    d = case(30)
    d["certificates"] = []
    r = review(30, d)
    assert (
        r["state"] == "blocked"
        and not r["certificate_verified"]
        and not r["ready_for_review"]
    )
    assert r["layers"]["manufacturing"] == "未授权"


def test_T087_identity_collision():
    d = case(30)
    for same in ("E1", "ｅ１", "Ｒ１", "Ａ１"):
        r = review(30, dict(d, visual_reviewer=same))
        assert r["state"] == "blocked" and not r["manufacturing_approved"]
    assert not review(30, dict(d, revoked=True))["ready_for_review"]


def test_T074_reused_component_change():
    m = group(121, True)
    d = m.examples()[121]
    shots = [dict(d["before"][4], id=f"shot{k}") for k in range(80)]
    for k in ("before", "after"):
        d[k].extend(deepcopy(shots))
    delta = m.run(121, d)["delta"]
    assert len(delta) == 85 and all(
        r["action"] == "build" and r["id"] != "F" for r in delta
    )
    d["after"] = deepcopy(d["before"])
    assert not m.run(121, d)["delta"]


def test_T056_localized_unexpected_rebuild():
    for i in (0, 2):
        d = case(39)
        d["patch"][i] = d["patch"][1]
        r = review(39, d)
        assert not r["ok"] and r["first_bad"] is not None
