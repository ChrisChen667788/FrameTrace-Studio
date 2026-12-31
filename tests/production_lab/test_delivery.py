"""Independent assertions on 50 local delivery operations and their rejection paths."""

import csv
import io
import json
from copy import deepcopy
from hashlib import sha256

import pytest

from frametrace.production_lab.core import checked_files, validate
from frametrace.production_lab.delivery import features
from frametrace.production_lab.delivery_common import sheet
from frametrace.production_lab.delivery_panel import demo_image, make_scene

FEATURES = {f.step: f for f in features()}


def run(step, **kwargs):
    feature = FEATURES[step]
    data = {**feature.example, **kwargs}
    validate(feature, data)
    snapshot = deepcopy(data)
    artifact = feature.run(data)
    assert data == snapshot
    checked_files(artifact.files)
    raw = next(r for n, r in artifact.files.items() if n.endswith(".json"))
    stored = json.loads(raw)
    assert stored["data"] == json.loads(json.dumps(artifact.data))
    assert not any(
        stored[k] for k in ("independent_acceptance", "dispatched", "published")
    )
    return artifact


def test_complete():
    assert list(FEATURES) == list(range(201, 251))
    assert len({f.run for f in FEATURES.values()}) == 50


@pytest.mark.parametrize(
    ("step", "path", "expected"),
    [
        (201, "anchors.0.start", 5),
        (202, "series.1.1", 1200),
        (203, "percent", 69.0),
        (204, "relative_percent", 25.0),
        (205, "ranks.p95", 320),
        (206, "deltas.1.change", 17),
        (207, "bars.1.1", 198),
        (208, "final", {"A": 1, "B": 1}),
        (209, "trace", [[0, 5], [2, 2], [4, 18], [7, 10]]),
        (210, "labels.0.display", "120.4毫秒"),
        (211, "selected", "V1"),
        (212, "trace.1.1", "reviewed"),
        (213, "differences.0.missing", ["quiz"]),
        (214, "records", [{"channel": "自助", "operator": "[已遮盖]"}]),
        (215, "findings.0.terms", [1]),
        (216, "peak", 42),
        (217, "hold", ["A"]),
        (218, "out_of_scope", [1]),
        (219, "revisit.S7.0.reference", None),
        (220, "next_in_minutes", 75),
        (221, "channels.codex.cap_fen", 11),
        (222, "quoted_fen", 48),
        (223, "groups", 3),
        (224, "adopted", False),
        (225, "scores.0.score", 85.9),
        (226, "consensus", False),
        (227, "checks.1.spread", 23),
        (228, "batches", []),
        (229, "deltas_fen.O1", 1),
        (230, "lookup", ["K1"]),
        (231, "critical", ["mesh", "render"]),
        (232, "assignments.2.wait", 9),
        (233, "slices.0.render", [0, 64]),
        (234, "rebuild", ["model", "frame"]),
        (235, "missing", [[50, 55], [96, 100]]),
        (236, "rejected.A.deficit", 4096),
        (237, "rollback", ["down2", "down1"]),
        (238, "volumes.0.free", 20),
        (239, "at_seconds", [10, 14, 22, 30]),
        (240, "shortfall", 724),
        (241, "changed", ["A"]),
        (242, "added", 2),
        (243, "missing", []),
        (244, "hold.S.via", ["M"]),
        (245, "follow_up", ["D1"]),
        (246, "shift", [["S1", 2, -1]]),
        (247, "redundant", 32000),
        (248, "head", "c" * 64),
        (249, "proposals", {"S2": "剖面"}),
        (250, "open", 5),
    ],
)
def test_delivery_artifact(step, path, expected):
    actual = run(step).data
    for field in path.split("."):
        actual = actual[int(field)] if field.isdigit() else actual[field]
    assert actual == expected


@pytest.mark.parametrize(
    ("step", "path", "value"),
    [
        (201, "claims.0.value", 29),
        (202, "target", "MW"),
        (203, "groups.1.hits", 91),
        (204, "current", 101),
        (205, "latency.0", -1),
        (206, "readings.2.reset_base", None),
        (207, "drivers.1.id", "sales"),
        (208, "periods.1.values.1.id", "C"),
        (209, "points", 3),
        (210, "script", "平均 {K3}"),
        (211, "policies.1.start", "2026-06-30"),
        (212, "events.1.actor", "U1"),
        (213, "assignments.0.role", "owner"),
        (214, "mask", ["channel"]),
        (215, "terms", ["--"]),
        (216, "seconds", 0),
        (217, "assets.0.hold", "false"),
        (218, "links.0.target", "unknown"),
        (219, "mentions.0.revision", 0),
        (220, "ladder.1.at", 0),
        (221, "scene.protected", [[1, 1, 2, 2]]),
        (222, "quotes.seedream.price_fen", 12),
        (223, "budget_fen", 50),
        (224, "channels.codex.authorized", False),
        (225, "ratings.A.light", 87.5),
        (226, "seats.1.batch", "R2"),
        (227, "seats.1.id", "J1"),
        (228, "events.1.batch", "B9"),
        (229, "events.1.fen", 16),
        (230, "attempts.0.state", "accepted"),
        (231, "jobs.0.after", ["render"]),
        (232, "machines", 0),
        (233, "count", 182),
        (234, "stages.0.old", "a" * 63),
        (235, "returns.0.start", 49),
        (236, "workers.1.id", "A"),
        (237, "steps.1.base", 3),
        (238, "objects.1.mib", 1024),
        (239, "ceiling", 1),
        (240, "cache.0.pinned", 1),
        (241, "current.1.id", "A"),
        (242, "after", "x\n" * 500 + "x"),
        (243, "received.0.content", True),
        (244, "materials.1.after", ["X"]),
        (245, "responses.0.recipient", "R9"),
        (246, "subtitles.0.id", "S9"),
        (247, "objects.1.bytes", 9),
        (248, "events.1.before", "a" * 64),
        (249, "remote", {"S1": "different"}),
        (250, "submitted.0.category", "unknown"),
    ],
)
def test_delivery_refusal(step, path, value):
    data = FEATURES[step].example
    container = data
    parts = path.split(".")
    for field in parts[:-1]:
        container = container[int(field)] if field.isdigit() else container[field]
    final = parts[-1]
    container[int(final) if final.isdigit() else final] = value
    with pytest.raises(ValueError):
        run(step, **data)


def test_no_cropped_numbers_or_ambiguous_quotes():
    item = FEATURES[201].example
    claim = item["claims"][0]
    claim.update(quote="8 kWh", value=8)
    with pytest.raises(ValueError):
        run(201, **item)
    item["pages"][0]["body"] = "8 kWh 再次 8 kWh"
    with pytest.raises(ValueError):
        run(201, **item)
    item["pages"][0]["body"] = "8 kWh"
    found = run(201, **item).data["anchors"][0]
    assert found["source_sha256"] == sha256(b"8 kWh").hexdigest() and found["end"] == 5


def test_empty_baseline_and_unexplained_residual():
    assert run(204, baseline=0).data == {"points": 25, "relative_percent": None}
    assert run(207, closing=180).data["residual"] == 2
    assert run(205, latency=list(range(1, 101))).data["ranks"]["p99"] == 99


def test_unrounded_provenance_and_formula_neutralization():
    data = run(210, script="{K1} 和 {K1}")
    assert len(data.data["labels"]) == 2
    assert data.files["script.txt"].decode() == "120.4毫秒 和 120.4毫秒"
    cells = ["=1+1", " \t+2", "@test", "-1", "＝SUM()"]
    out = sheet(["header"], [cells]).decode("utf-8-sig")
    assert list(csv.reader(io.StringIO(out)))[1] == ["'" + c for c in cells]


def test_usage_date_and_reassigned_author():
    assert run(211, as_of="2026-07-01").data["selected"] == "V2"
    assert run(211, as_of="2027-01-01").data["selected"] is None
    events = [
        {"seq": i, "actor": name, "action": task}
        for i, (name, task) in enumerate(
            [("A", "submit"), ("B", "return"), ("C", "submit"), ("C", "approve")]
        )
    ]
    with pytest.raises(ValueError):
        run(212, events=events)
    events[-1]["actor"] = "A"
    assert run(212, events=events).data["end"] == "reviewed"


def test_reports_drop_internal_tokens_and_raw_material():
    assert "internal12" not in json.dumps(run(215).data)
    material = b"".join(run(214).files.values()).decode()
    assert all(marker not in material for marker in ("R1", "样例岗位", "不带出"))
    assert run(216, hours=[{"arrivals": 0}] * 24).data["backlog"] == 0
    assert run(220, elapsed=120).data["route"][-1] == "lead"


def test_frozen_limit_and_quotes_never_use_total_instead_of_per_channel():
    frozen = run(221).data["channels"]
    assert len({r["frozen"] for r in frozen.values()}) == 1
    assert (
        run(221, cap_fen=12).data["channels"]["codex"]["frozen"]
        != frozen["codex"]["frozen"]
    )
    with pytest.raises(ValueError):
        run(222, budget_fen=65)
    with pytest.raises(ValueError):
        run(222, as_of="2026-02-02")
    assert run(222).data["ceiling_fen"] == 66


def test_actual_pixels_and_locked_region():
    data = FEATURES[224].example
    images = data["channels"]
    assert len(set(run(224).data["files"].values())) == 3
    saved = images.pop("minimax")
    with pytest.raises(ValueError):
        run(224, **data)
    images["minimax"] = deepcopy(images["seedream"])
    with pytest.raises(ValueError, match="相同"):
        run(224, **data)
    images["minimax"] = saved
    data["scene"].update(reference=demo_image(235), protected=[[4, 4, 10, 10]])
    for image in images.values():
        image["contract"] = make_scene(data["scene"]).contract
    with pytest.raises(ValueError, match="锁区"):
        run(224, **data)
    data["scene"]["protected"] = [[0, 0, 1, 1]]
    for image in images.values():
        image["contract"] = make_scene(data["scene"]).contract
    assert run(224, **data).data["adopted"] is False


def test_ineligibility_disagreement_ties_and_anonymous_output():
    scores = run(225)
    assert not scores.data["scores"][2]["eligible"]
    assert b"provider" not in b"".join(scores.files.values())
    values = FEATURES[226].example
    values["seats"][1]["aligned"] = deepcopy(values["seats"][0]["aligned"])
    assert run(226, **values).data["consensus"]
    for seat in values["seats"]:
        seat["aligned"]["B"] = deepcopy(seat["aligned"]["A"])
    out = run(226, **values).data
    assert (
        out["floor_status"] == "tie" and out["keep_original"] and not out["consensus"]
    )
    values["seats"].pop()
    with pytest.raises(ValueError):
        run(226, **values)


def test_retry_no_blind_resubmission():
    rows = FEATURES[230].example["attempts"]
    rows.append({**rows[0], "id": "A2"})
    with pytest.raises(ValueError):
        run(230, attempts=rows)
    rows[0]["state"] = "rejected"
    assert run(230, attempts=rows).data["lookup"] == ["K1"]
    rows[1]["contract"] = "0" * 64
    with pytest.raises(ValueError):
        run(230, attempts=rows)
    assert run(239, state="ambiguous_order").data["at_seconds"] == []


def test_shard_boundary_exactly_once_and_full_order():
    slices = run(233, frames=997, count=20, handles=50).data["slices"]
    assert [i for s in slices for i in range(*s["retain"])] == list(range(997))
    for r in slices:
        a, b = r["render"]
        assert 0 <= a < b <= 997 and [a + r["trim"][0], b - r["trim"][1]] == r["retain"]
    jobs = [
        {"id": str(i), "start": r["retain"][0], "stop": r["retain"][1]}
        for i, r in enumerate(slices)
    ]
    assert run(235, frames=997, returns=jobs[::-1]).data["count"] == 0
    assert run(237, from_rev=3, to_rev=1).data["plan"] == ["down2", "down1"]


def test_fingerprint_and_no_artificial_checkoff():
    assert run(243, received=[{"id": "S1", "content": "结构剖面\n"}]).data[
        "mismatch"
    ] == ["S1"]
    slots = FEATURES[250].example
    slots["submitted"] = [
        {"target": t, "category": k, "sha": sha256((t + k).encode()).hexdigest()}
        for t in slots["targets"]
        for k in slots["categories"]
    ]
    data = run(250, **slots).data
    assert data["open"] == data["verified"] == 0 and not data["independent_acceptance"]
    slots["submitted"][1]["sha"] = slots["submitted"][0]["sha"]
    with pytest.raises(ValueError):
        run(250, **slots)
