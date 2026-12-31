"""Executable positive and negative examples for each release-film action."""

import itertools
import json
from copy import deepcopy
from types import SimpleNamespace
from xml.etree.ElementTree import fromstring

import pytest

from frametrace.advisor.catalog import validate_object
from frametrace.advisor.datafilm import ACTIONS
from frametrace.studio_ops import n045


def fixture(name):
    return deepcopy(ACTIONS["film_" + name]["example"])


def run(name, d):
    return ACTIONS["film_" + name]["run"](d)


def reject(name, d):
    with pytest.raises(ValueError):
        run(name, d)


@pytest.mark.parametrize("key", sorted(ACTIONS))
def test_contract(key):
    spec = ACTIONS[key]
    d = deepcopy(spec["example"])
    result = spec["run"](d)
    assert result["ok"] is True
    assert result == spec["run"](deepcopy(d))
    assert validate_object(json.loads(json.dumps(result, allow_nan=False))) == result
    assert d == spec["example"]
    with pytest.raises(ValueError):
        spec["run"]({})
    with pytest.raises(ValueError):
        spec["run"]({**d, "unrecognized": True})


def test_sources():
    d = fixture("sources")
    d["documents"] = {"run": {"a~/b": [8]}}
    m = d["metrics"][0]
    m["source"]["pointer"] = "/a~0~1b/0"
    e = m["evidence"]
    for cat in ("measured", "historical-local"):
        e.update(
            category=cat,
            date="2026-02-01",
            model="演示",
            hardware="桌面",
            workload="问答",
            boundary="本机",
        )
        out = run("sources", d)["metrics"][0]
        assert "2026-02-01" in out["caption"] and len(out["ref"]["sha256"]) == 64
        if cat == "historical-local":
            assert "历史" in out["caption"]
        del e["boundary"]
        reject("sources", d)
    e.update(category="vendor-reported", url="https://example.com/reference")
    assert "厂商" in run("sources", d)["metrics"][0]["caption"]
    m["value"] = 9
    reject("sources", d)
    m["value"] = 8
    for path in ("/a~0~1b/-1", "/a~0~1b/00", "/missing", "a", "/~2"):
        m["source"]["pointer"] = path
        reject("sources", d)
    m["source"] = {"file": "../secret", "pointer": "/a"}
    reject("sources", d)


def test_shortlist():
    d = fixture("shortlist")
    d["candidates"].append(
        dict(d["candidates"][0], id="winner", scores={"工程师": 95}, category="planned")
    )
    out = run("shortlist", d)
    assert out["topics"][0]["id"] == "winner" and out["groups"]["planned"] == ["winner"]
    assert out["skipped"][0]["id"] == "m1"
    del d["candidates"][1]
    reject("shortlist", d)


def test_checkpoints():
    d = fixture("checkpoints")
    r = run("checkpoints", d)
    assert r["best"]["step"] == 40 and r["keys"][-1]["frame"] == 89
    assert r["keys"][1]["x"] - 56 == pytest.approx((r["keys"][2]["x"] - 56) / 4)
    assert "验证损失" in r["title"]
    assert fromstring(r["svg"]).tag.endswith("svg")
    for points in ([[1, 0], [1, 2]], [[1, 1], [0, 3]], [[0, 1], [10, -2]]):
        reject("checkpoints", {**d, "points": points})
    reject("checkpoints", {**d, "frames": 2})


def test_scores():
    d = fixture("scores")
    r = run("scores", d)
    assert r["accuracy"]["ratio"] == 0.5 and r["agreement"]["ratio"] == 1
    assert (
        r["coverage"]["ratio"] == 2 / 3 and len({c["color"] for c in r["cells"]}) == 3
    )
    d["samples"][1]["replay"] = None
    assert run("scores", d)["agreement"]["total"] == 1
    d["samples"][2]["replay"] = False
    reject("scores", d)
    d["samples"] = [d["samples"][0]] * 2
    reject("scores", d)


def test_throughput():
    d = fixture("throughput")
    d["runs"].append(dict(d["runs"][0], id="F", ttft_ms=None, status="failed"))
    r = run("throughput", d)
    assert r["failed"] == r["truncated"] == 1 and r["tokens_per_second"] == 16
    assert r["ttft_ms"]["p95"] == 200 and r["total_ms"]["p95"] == 1800
    d["runs"][0]["ttft_ms"] = 1801
    reject("throughput", d)
    d["runs"][0]["ttft_ms"] = 10
    d["runs"][0]["scope"]["hardware"] = "Other"
    reject("throughput", d)
    reject("throughput", {"runs": d["runs"][2:]})


def test_compare():
    d = fixture("compare")
    r = run("compare", d)
    assert r["preference"]["tie"] == 1 and r["pairs"][0]["delta_ms"] == 120
    assert not run("compare", {**d, "min_votes": 2})["ok"]
    assert not run("compare", {**d, "right": []})["ok"]
    assert not run("compare", {**d, "votes": []})["ok"]
    d["right"][0]["prompt"] = "不同题"
    assert run("compare", d)["comparable"] == 0
    d["right"][0]["status"] = "truncated"
    assert len(run("compare", d)["pairs"][0]["issues"]) == 2
    d["votes"] *= 2
    reject("compare", d)


def test_comparison_declared_equal_terms_only():
    d = fixture("compare")
    assert not run("compare", d)["budget_comparable"]
    terms = {
        "brief_sha256": "c" * 64,
        "currency": "CNY",
        "cap_minor": 100,
        "used_minor": 75,
        "licensed": True,
    }
    d["left"][0]["contract"] = terms
    assert not run("compare", d)["comparable"]
    for field, value in (
        ("currency", "USD"),
        ("brief_sha256", "e" * 64),
        ("cap_minor", 101),
        ("used_minor", 102),
        ("licensed", False),
    ):
        d["right"][0]["contract"] = {**terms, field: value}
        r = run("compare", d)
        assert not r["comparable"] and not sum(r["preference"].values())
    d["right"][0]["contract"] = {**terms, "used_minor": 62}
    assert run("compare", d)["budget_comparable"] == 1
    d["votes"].append({**d["votes"][0], "judge": "ｊ０１"})
    reject("compare", d)


def test_trace():
    d = fixture("trace")
    r = run("trace", d)
    assert r["retries"] == r["failed"] == r["accepted"] == 1
    assert len(r["edges"]) == len(r["nodes"]) - 1
    assert not run("trace", {"events": d["events"][:-1]})["ok"]
    d["events"][-1]["actor"] = "A"
    reject("trace", d)
    del d["events"][1]
    reject("trace", {"events": d["events"][:-1]})


def test_citations():
    d = fixture("citations")
    r = run("citations", d)
    assert r["recall"]["ratio"] == r["citations"]["ratio"] == 1
    d["claims"][0]["cited"] = ["D2"]
    r = run("citations", d)
    assert not r["ok"] and r["unsupported"] == ["A"] and not r["edges"][0]["supported"]
    d["retrieved"] = ["D1"]
    reject("citations", d)
    d["retrieved"] = ["D3"]
    reject("citations", d)


def test_boundary():
    d = fixture("boundary")
    assert not run("boundary", d)["hops"][0]["crossing"]
    assert not run("boundary", {**d, "observation": ""})["ok"]
    d["components"][1]["zone"] = "cloud"
    assert len(run("boundary", d)["risks"]) == 2
    d["flows"][0]["dst"] = "Z"
    assert not run("boundary", d)["ok"]


def test_storyboard():
    d = fixture("storyboard")
    d["topics"] = run("shortlist", fixture("shortlist"))["topics"]
    r = run("storyboard", d)
    cuts = r["cuts"]
    assert sum(c["frames"] for c in cuts) == r["frames"] == 720
    assert cuts[0]["start"] == 0 and cuts[-1]["end"] == 720
    assert all(a["end"] == b["start"] for a, b in itertools.pairwise(cuts))
    doc = n045.build(SimpleNamespace(pid="P", report=None), r["n045"])
    assert [c["id"] for c in doc["cuts"]] == [c["id"] for c in cuts]
    reject("storyboard", {**d, "seconds": 5})
    reject("storyboard", {**d, "closing": "Other"})
    d["topics"][0]["caption"] = ""
    reject("storyboard", d)


def test_shots():
    d = fixture("shots")
    b = deepcopy(d["shots"][0])
    b["id"] = "C003"
    b["objects"][1]["state"] = "已查"
    d["shots"].append(b)
    r = run("shots", d)
    assert r["changes"][0]["id"] == "索引" and r["n050"][1]["items"] == b["path"]
    b["trigger"] = ""
    reject("shots", d)
    b["trigger"] = "回执"
    b["objects"][0]["color"] = "#aaaaaa"
    reject("shots", d)
    b["objects"][0]["color"] = "#22bbcc"
    b["path"].append("missing")
    reject("shots", d)


def test_typography():
    d = fixture("typography")
    r = run("typography", {**d, "title": "训练 <A&B>"})
    for k in ("wide", "portrait"):
        assert (
            "训练 <A&B>" in "".join(fromstring(r[k]).itertext())
            and "&lt;A&amp;B&gt;" in r[k]
        )
    assert fromstring(r["wide"]).get("width") != fromstring(r["portrait"]).get("width")
    for key in ("metric", "caption", "title"):
        reject("typography", {**d, key: "长" * 80})


def test_dubbing():
    d = fixture("dubbing")
    r = run("dubbing", d)
    assert r["takes"][0]["read"] == "打开 诶艾工作室"
    assert (
        "AI Studio" in r["srt"]["zh"]
        and r["srt"]["zh"].splitlines()[1] == r["srt"]["en"].splitlines()[1]
    )
    assert "00:00:04,000" in r["srt"]["en"]
    d["cues"][0]["end"] = 2
    assert run("dubbing", d)["retake"] == [1]
    reject("dubbing", {**d, "cues": d["cues"] * 2})
    reject("dubbing", {**d, "terms": {"": "x"}})
    d["cues"][0]["en"] = ""
    reject("dubbing", d)


def test_anchor():
    d = fixture("anchor")
    r = run("anchor", d)["anchors"][0]
    assert r["nearest"] == 30 and r["shift"] == -1
    assert run("anchor", {**d, "tolerance": 0})["listen"] == ["W1"]
    reject("anchor", {**d, "words": d["words"] * 2})
    reject("anchor", {**d, "words": d["words"] + [dict(d["words"][0], id="W2")]})
    d["words"][0]["sample"] = 300000
    reject("anchor", d)


def test_budget():
    d = fixture("budget")
    r = run("budget", d)
    assert r["batch"] == 350 and r["batches"] == 3 and r["last_batch"] == 20
    assert r["total_s"] == pytest.approx(3 * 4.2 + 717 * 1.3 + 24)
    for field in ["vram_free_mb", "free_bytes"]:
        r = run("budget", {**d, field: 1})
        assert not r["ok"] and r["batch"] is None
    reject("budget", {**d, "free_bytes": -1})


def test_invariants():
    d = fixture("invariants")
    assert run("invariants", d)["retain"] == "fine"
    d["fine"][0].update(value=9, src="R", dst="Q", permission="公开", frame=35)
    r = run("invariants", d)
    assert r["retain"] == "proxy" and not r["ok"] and len(r["changes"]) == 5


def test_redo():
    d = fixture("redo")
    r = run("redo", d)
    assert r["reuse"] == ["C002"] and "visual" not in r["plans"][0]["rebuild"]
    d["shots"][0]["after"]["narration"] = "N2"
    layers = run("redo", d)["plans"][0]["rebuild"]
    assert {"audio", "timing", "visual", "subtitles"} <= set(layers)
    d["shots"][0]["locks"] = ["audio"]
    assert run("redo", d)["execute"] == []
    del d["shots"][0]["before"]["model"]
    reject("redo", d)


def test_seek():
    d = fixture("seek")
    r = run("seek", d)
    assert r["reports"][0]["coverage"]["ratio"] == 2 / 48
    samples = d["shots"][0]["samples"]
    samples[2]["hash"] = "b" * 64
    assert not run("seek", d)["ok"]
    samples[0]["hash"] = "b" * 64
    samples[1]["pixels"] = 0
    assert len(run("seek", d)["reports"][0]["issues"]) == 2


def test_delivery():
    d = fixture("delivery")
    assert run("delivery", d)["offsets"]["audio_vs_video_ms"] == 0
    d["probe"]["audio"]["end_ms"] = 10050
    assert not run("delivery", d)["ok"]
    d["probe"]["audio"] = None
    assert not run("delivery", d)["ok"]
    d["target"]["audio"] = "silent"
    assert run("delivery", d)["ok"]
    d["probe"].update(frames=299, width=1080, height=1920, video="other", fps="30")
    assert len(run("delivery", d)["failed"]) == 5


def test_handoff():
    d = fixture("handoff")
    r = run("handoff", d)
    assert not r["published"] and len(r["manifest"]) == 6
    d["after"]["script"] = "b" * 64
    del d["received"]["poster"]
    d["received"]["video"]["revision"] = "R1"
    d["review"]["heard"] = False
    r = run("handoff", d)
    assert not r["ok"] and len(r["issues"]) == 4
