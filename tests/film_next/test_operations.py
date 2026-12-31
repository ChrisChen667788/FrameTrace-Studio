"""Exercise real local artifacts; no external models, hosted jobs or reviewer identities."""

import base64
import io
import json
import xml.etree.ElementTree as ET
from copy import deepcopy

import pytest
from PIL import Image

from frametrace.advisor.datafilm import digest
from frametrace.art_review.scene import (
    PROVIDERS,
    SLOTS,
    WEIGHTS,
    decode,
    preview,
    unbox,
)
from frametrace.art_review.scene import digest as image_hash
from frametrace.film_next import examples, run
from frametrace.film_next.comparison import freeze
from frametrace.film_next.sources import freeze as pin_metric
from frametrace.power_review.common import sha256, wave_data

INPUTS = examples()


def sample(n):
    return deepcopy(INPUTS[n])


def files(r):
    return {
        x["name"]: base64.b64decode(x["base64"], validate=True) for x in r["artifacts"]
    }


@pytest.mark.parametrize("n", range(51, 61))
def test_local_only(n):
    data = sample(n)
    result = run(n, data)
    assert data == INPUTS[n]
    assert result["state"] == "review" and not result["independent_acceptance"]
    assert result["scope"] and result["issues"] == []
    json.dumps(result, allow_nan=False)
    if "svg" in result:
        assert ET.fromstring(result["svg"]).tag.endswith("svg")
    with pytest.raises(ValueError):
        run(n, {**data, "extra": None})


def hundred():
    d = sample(51)
    src = d["documents"]["run"]
    src["samples"] = list(range(100))
    src["population"] = 100
    raw = d["metrics"].pop()
    for i in range(100):
        m = {
            **raw,
            "id": f"m{i}",
            "source": {"file": "run", "pointer": f"/samples/{i}"},
            "value": i,
            "denominator": 100,
        }
        d["metrics"].append(m)
        d["approved"][m["id"]] = pin_metric(m, src)
    return d


def test_51_increment():
    result = run(51, hundred())
    assert len(result["cards"]) == 100
    outputs = files(result)
    script = outputs["claims.md"].decode()
    srt = outputs["claims.srt"].decode()
    for i, row in enumerate(result["cards"]):
        assert row["value"] == i
        assert row["ref"]["pointer"] == f"/samples/{i}"
        assert row["badge"] in script and row["badge"] in srt
        assert f"m{i} · 测试样例" in row["badge"]
    assert "00:06:40,000" in srt


@pytest.mark.parametrize(
    "field", ["value", "source", "boundary", "pointer", "denominator"]
)
def test_51_negative(field):
    d = sample(51)
    raw = d["metrics"][0]
    if field == "source":
        del raw[field]
    elif field == "boundary":
        raw["evidence"]["boundary"] = ""
    elif field == "pointer":
        raw["source"]["pointer"] = "/x"
    else:
        raw[field] += 1
    with pytest.raises(ValueError):
        run(51, d)


def test_51_rollback():
    d = sample(51)
    d["documents"]["run"]["published"] = "2026-01-01"
    result = run(51, d)
    assert not result["cards"] and not result["artifacts"] and result["issues"]
    d["approved"] = result["pending"]
    assert run(51, d)["cards"][0]["published"] == "2026-01-01"
    d["documents"]["copy"] = d["documents"]["run"]
    d["metrics"][0]["source"]["file"] = "copy"
    assert not run(51, d)["cards"]


def _ballot(d, winner):
    review = run(52, d)
    proof = files(review)["blind.png"]
    with Image.open(io.BytesIO(proof)) as sheet:
        assert sheet.size == (1024, 624)
        # Compare visible, decoded candidates instead of relying on the randomized order.
        target = decode(unbox(d["variants"][winner]["image"])[1]).convert("RGB")
        scores = {}
        for i, label in enumerate(SLOTS, 1):
            x, y = i % 2 * 512 + 144, i // 2 * 312 + 80
            candidate = sheet.crop((x, y, x + 224, y + 128))
            scores[label] = dict.fromkeys(
                WEIGHTS, 100 if candidate.tobytes() == target.tobytes() else 81
            )
    return {**review["blind"], "ratings": scores, "independent": True}


@pytest.mark.parametrize("provider", list(PROVIDERS))
def test_52_increment(provider):
    d = sample(52)
    d["ballot"] = _ballot(d, provider)
    decision = run(52, d)
    assert decision["winner"] == PROVIDERS[provider]
    assert decision["sent"] is False
    d["variants"][provider]["version"] = "changed"
    with pytest.raises(ValueError):
        run(52, d)


@pytest.mark.parametrize(
    "key",
    [
        "contract",
        "cap_fen",
        "used_fen",
        "licensed",
        "lock",
        "duplicate",
        "missing",
        "topics",
    ],
)
def test_52_negative(key):
    d = sample(52)
    v = d["variants"]["codex"]
    if key == "lock":
        im = decode(unbox(v["image"])[1])
        im.putpixel((3, 3), (233, 5, 6, 255))
        v["image"] = preview(im)
        v["sha256"] = image_hash(unbox(v["image"])[1])
    elif key == "duplicate":
        d["variants"]["seedream"] = v
    elif key == "missing":
        del d["variants"]["minimax"]
    elif key == "topics":
        d["candidates"].pop()
        with pytest.raises(ValueError):
            run(52, d)
        return
    else:
        v[key] = {
            "contract": "different",
            "cap_fen": 1,
            "used_fen": 2,
            "licensed": False,
        }[key]
    r = run(52, d)
    assert r["state"] == "blocked" and "blind" not in r and not r["winner"]


def test_52_rollback():
    d = sample(52)
    d["ballot"] = _ballot(d, "codex")
    d["ballot"]["ratings"] = {k: dict.fromkeys(WEIGHTS, 91) for k in SLOTS}
    result = run(52, d)
    assert result["decision"]["status"] == "tie" and result["retain"] == "reference"
    old = d["scene"]["reference"]
    d["approval"]["licensed"] = False
    assert "artifacts" not in run(52, d)
    assert d["scene"]["reference"] == old


def test_53_increment():
    d = sample(53)
    result = run(53, d)
    assert result["gaps"] == 1 and result["best"]["step"] == 11
    assert result["keys"][1][1] == 56 + 848 * 3 / 40
    assert result["keys"][2][2] is None
    assert result["svg"].count("M") == 3
    d["points"] = [[i * 3, 10001 - i] for i in range(10000)]
    d["frames"] = 10000
    long = run(53, d)
    assert long["best"]["frame"] == 9999 and long["best"]["step"] == 29997


@pytest.mark.parametrize(
    "points",
    [[[3, 1], [3, 2]], [[4, 1], [2, 2]], [[0, -1], [1, 2]], [[0, None], [1, None]]],
)
def test_53_negative(points):
    with pytest.raises(ValueError):
        run(53, {**sample(53), "points": points})
    with pytest.raises(ValueError):
        run(53, {**sample(53), "frames": 2})


def test_53_rollback():
    d = sample(53)
    svg = run(53, d)["svg"]
    for k in ("manim", "hyperframes"):
        drafts = files(run(53, {**d, "format": k}))
        assert drafts["checkpoints.svg"].decode() == svg
        if k == "manim":
            compile(drafts["checkpoints.py"], "checkpoints.py", "exec")
        else:
            assert b"window.__timelines" in drafts["checkpoints.html"]


def _edit():
    d = sample(54)
    original = run(54, d)
    d["edit"] = {
        "id": "Q10",
        "revision": original["revision"],
        "correct": True,
        "replay": False,
    }
    return d, original, run(54, d)


def test_54_increment():
    _, before, after = _edit()
    assert "90.0%" in before["narration"] and "88.9%" in before["narration"]
    assert before["report"]["agreement"]["ratio"] is None
    assert after["report"]["agreement"]["total"] == 1
    for output in [
        after["svg"],
        after["narration"],
        files(after)["script.md"].decode(),
    ]:
        assert "9/10" in output and "8/9" not in output and "10/10" in output


def test_54_negative():
    d = sample(54)
    d["samples"][9]["replay"] = True
    with pytest.raises(ValueError):
        run(54, d)
    d["samples"][9]["id"] = "Q1"
    with pytest.raises(ValueError):
        run(54, d)


def test_54_rollback():
    d, before, after = _edit()
    d["samples"] = after["samples"]
    with pytest.raises(ValueError):
        run(54, d)
    d["edit"] = after["undo"]
    assert run(54, d)["svg"] == before["svg"]


def test_55_increment():
    d = sample(55)
    result = run(55, d)
    s = result["stream"]
    assert s["retries"] == s["failed"] == s["truncated"] == 1
    assert s["tokens_per_second"] == 12 / 2.8
    assert s["ttft_ms"]["p95"] == 100 and s["last_ms"]["p95"] == 800
    assert s["queue_ms"]["p95"] == 20 and result["warnings"]
    for a in d["stream"]:
        a["scope"]["concurrency"] = 2
    d["stream"][2].update(queued_ms=1200, start_ms=1300, first_ms=1400)
    assert run(55, d)["stream"]["peak"] == 2
    with pytest.raises(ValueError):
        run(55, {**d, "basis": "serial"})


def test_55_negative():
    for bad in (
        {"first_ms": 4000},
        {"status": "failed"},
        {"scope": {}},
        {"tokens": -1},
        {"id": "r0"},
    ):
        d = sample(55)
        d["stream"][1].update(bad)
        with pytest.raises(ValueError):
            run(55, d)


def test_55_rollback():
    d = sample(55)
    result = run(55, d)
    assert run(55, {**d, "basis": "serial"})["stream"]["tokens_per_second"] == 15
    assert run(55, d) == result


def _pin(case):
    case["pin"] = freeze(case)
    for vote in case["ballots"]:
        vote["pin"] = case["pin"]


@pytest.mark.parametrize("kind", ["asset", "film", "shot"])
def test_56_increment(kind):
    d = sample(56)
    c = d["cases"][0]
    c["kind"] = kind
    c["left"]["fees_fen"] = [2, 1]
    c["cap_fen"] = 3
    c["ballots"][0].update(left=[[0, 5000], [5000, 10800]], pick="left")
    _pin(c)
    d["axes"] += [f"k{i}" for i in range(27)]
    r = run(56, d)
    assert r["cases"][0]["charges"]["left"]["failed_fen"] == 2
    assert r["axes"][0]["preferences"] == {"left": 1, "right": 0, "tie": 1}
    assert len(r["axes"]) == 28 and r["axes"][1]["left_wilson95"] is None


@pytest.mark.parametrize(
    "bad",
    [
        "missing",
        "budget",
        "identity",
        "watch",
        "repeat",
        "key",
        "truncated",
        "actor",
        "license",
        "labor",
    ],
)
def test_56_negative(bad):
    d = sample(56)
    c = d["cases"][0]
    if bad == "missing":
        c["left"] = None
    elif bad == "budget":
        c["left"]["fees_fen"] = [22, 3]
    elif bad == "identity":
        c["right"]["masked"] = False
    elif bad == "watch":
        c["ballots"][1]["right"] = [[0, 5000], [0, 5000], [0, 5000]]
    elif bad == "repeat":
        c["ballots"][1]["judge"] = "ｊ０１"
    elif bad == "key":
        c["left"]["id"] = "Q2"
    elif bad == "truncated":
        c["left"]["status"] = "truncated"
    elif bad == "actor":
        c["ballots"][1]["judge"] = "OPERATOR-left"
    elif bad == "license":
        c["right"]["licensed"] = False
    else:
        c["left"]["labor_s"] = 21
    _pin(c)
    r = run(56, d)
    assert r["issues"] and not r["cases"][0]["picks"] and not r["axes"][0]["comparable"]
    if bad == "budget":
        assert r["cases"][0]["charges"]["left"]["failed_fen"] == 22


def test_56_rollback():
    d = sample(56)
    c = d["cases"][0]
    c["ballots"][0]["pick"] = "left"
    assert run(56, d)["axes"][0]["preferences"]["left"] == 1
    c["mapping"] = digest("new")
    assert not run(56, d)["cases"][0]["picks"]


@pytest.mark.parametrize(
    ("key", "name"),
    [
        ("timeout", "工具超时"),
        ("denied", "授权"),
        ("quota", "预算"),
        ("decode", "媒体解码"),
        ("interrupted", "进程中断"),
    ],
)
def test_57_increment(key, name):
    d = sample(57)
    d["jobs"][0]["inputs"]["secret"] = "do-not-print"
    d["events"][3].update(fault=key, fee_fen=8)
    d["events"][6]["fee_fen"] = 12
    r = run(57, d)
    assert r["attempts"][0]["fault"] == name and r["retries"] == 1
    assert "do-not-print" not in json.dumps(r)
    assert r["costs"]["fen_per_reviewed_minute"] == 240
    assert r["max_wait_ms"] == 100 and r["costs"]["failed_fen"] == 8


def test_57_negative():
    d = sample(57)
    d["events"][-1]["actor"] = "ａ"
    with pytest.raises(ValueError):
        run(57, d)
    d = sample(57)
    del d["events"][1]
    with pytest.raises(ValueError):
        run(57, d)


def test_57_rollback():
    d = sample(57)
    d["events"].pop()
    d["stop_diagnostics"] = True
    r = run(57, d)
    assert r["reported_accepts"] == 0 and r["controls"]["production"] == "unchanged"
    assert r["costs"]["fen_per_reviewed_minute"] is None


def test_58_increment():
    d = sample(58)
    d["corpus"].append({"id": "D2", "body": "覆盖率保密", "vector": [1, 0]})
    d["manual"].insert(0, "D2")
    r = run(58, d)
    assert "D2" not in json.dumps(r) and "保密" not in str(r)
    assert all(rate["ratio"] == 1 for rate in r["recall"].values())
    assert r["links"][0]["quote"] == d["corpus"][0]["body"]


def test_58_negative():
    d = sample(58)
    d["corpus"][0]["body"] = "敏感替换"
    d["algorithm"] = "manual"
    r = run(58, d)
    assert r["issues"] and not r["links"] and "敏感" not in str(r)
    d["permitted"] = []
    assert not run(58, d)["links"]


def test_58_rollback():
    d = sample(58)
    d["claims"][0]["anchors"] = []
    result = run(58, d)
    assert result["report"]["unsupported"] == ["A"] and not result["links"]


def test_59_increment():
    d = sample(59)
    assert run(59, d)["materials"][0]["hops"][0]["zones"] == ["local", "local"]
    d["components"][1]["endpoint"] = digest("changed")
    r = run(59, d)
    assert r["issues"] and not r["sent"] and not r["dispatch"]
    assert "ZGVtbw==" not in str(r)


@pytest.mark.parametrize("kind", ["text", "drawing", "image", "link", "voice", "mask"])
def test_59_negative(kind):
    d = sample(59)
    d["materials"][0].update(kind=kind)
    d["components"][1]["zone"] = "cloud"
    for change in (
        {"network": False},
        {"egress": False},
        {"tenant": "b"},
        {"observation": None},
    ):
        d["policy"].update(change)
        d["routes"][0]["permission"] = run(59, d)["materials"][0]["pin"]
        r = run(59, d)
        assert r["issues"] and r["sent"] == [] and r["fallback"] == "local-readonly"


def test_59_rollback():
    d = sample(59)
    d["materials"][0]["base64"] = "T0s="
    assert run(59, d)["state"] == "blocked"
    d["materials"] = sample(59)["materials"]
    assert run(59, d)["state"] == "review"


def _score():
    sha = digest("reference-only")
    return {
        "sha256": sha,
        "origin": "licensed-stems",
        "bpm": 120,
        "offset_frame": 0,
        "duck_db": 9,
        "grant": {
            "holder": "Demo",
            "sha256": sha,
            "film": True,
            "track": True,
            "stems": True,
        },
    }


def test_60_increment():
    d = sample(60)
    wav = wave_data(bytes(8000 * 2 * 30), 8000)
    d["dialogue"].update(wav=base64.b64encode(wav).decode(), sha256=sha256(wav))
    for origin in ("licensed-stems", "local", "api-receipt"):
        d["music"] = {**_score(), "origin": origin}
        result = run(60, d)
        assert result["plan"]["music"]["beat_frames"] == list(range(0, 720, 12))
        assert result["plan"]["music"]["gain_db"][:2] == [[48, -9], [212, 0]]
        assert files(result)["dialogue.wav"] == wav
        assert "music.wav" not in files(result)


def test_60_negative():
    for change in ({"closing": "错"}, {"seconds": 3}, {"topics": []}):
        d = sample(60)
        d["spec"].update(change)
        with pytest.raises(ValueError):
            run(60, d)
    for k in ("track", "stems", "film", "sha256"):
        d = sample(60)
        d["music"] = _score()
        d["music"]["grant"][k] = False
        r = run(60, d)
        assert r["state"] == "blocked" and not files(r) and not r["plan"]["music"]


def test_60_rollback():
    d = sample(60)
    d["spec"]["seconds"] = 1800
    d["music"] = _score()
    before = run(60, d)["plan"]
    d["music"] = None
    r = run(60, d)
    assert r["plan"]["cuts"] == before["cuts"]
    for p in d["profiles"]:
        layout = r["options"][p["id"]]
        assert layout["frames"] == 43200
        assert sum(c["frames"] for c in layout["cuts"]) == 43200
        assert max(c["frames"] for c in layout["cuts"]) <= p["max_frames"]
    assert r["options"]["short"]["missing"] == ["portrait"]
    d["required"] = True
    assert not files(run(60, d))
