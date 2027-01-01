"""Engineering controls for measured-speed ingestion, lock handling and handoff."""

import json
from copy import deepcopy
from fractions import Fraction
from math import ceil

import pytest

from frametrace.industrial_review import examples, run
from tools.check_conveyor import evaluate


def measured():
    d = examples()[24]
    d["telemetry"] = {
        "offset_m": [1, 2, 3],
        "max_gap_ms": 500,
        "max_step_m_s": 0.5,
        "max_accel_m_s2": 2,
        "samples": {
            k: [{"ms": 500 * i, "m_s": v} for i, v in enumerate(curve)]
            for k, curve in [("B1", [1, 2, 1, 2, 3, 3]), ("B2", [1] * 7)]
        },
    }
    for leg in d["legs"]:
        leg["audio_sample"] = leg["arrive_frame"] * 2000
    return d


def test_sampled_path_and_dwell():
    d = measured()
    original = deepcopy(d)
    result = run(24, d)
    assert result["ok"] and d == original
    a, b = result["segments"]
    assert a["tracking"][12]["target_m"] == [0.75, 0, 0]
    assert a["tracking"][6]["target_m"] == [0.3125, 0, 0]
    assert a["tracking"][12]["camera_m"] == [1.75, 2, 3]
    assert a["tracking"][-1]["target_m"] == b["tracking"][0]["target_m"] == [5, 0, 0]
    assert [r["frame"] for seg in (a, b) for r in seg["tracking"]] == list(
        range(10, 154)
    )
    d["legs"][0]["dwell_s"] += 2
    revised = run(24, d)
    assert revised["proposed_cues"] == [
        {"id": "B2", "camera_frame": 202, "audio_sample": 404000}
    ]
    assert revised["segments"][0]["tracking"][:72] == a["tracking"]
    d["legs"][1]["locked"] = True
    blocked = run(24, d)
    assert blocked["blocked"] == ["B2"] and not blocked["proposed_cues"]


def test_samples_not_frames_only():
    d = measured()
    d["legs"][0]["audio_sample"] += 1
    r = run(24, d)
    assert r["blocked"] == ["B1"] and not r["proposed_cues"]
    assert r["segments"][0]["within_one_frame"]
    assert not r["ok"]


def test_telemetry_breaks():
    d = measured()
    d["telemetry"].update(max_gap_ms=490, max_accel_m_s2=1.9)
    d["legs"][0].update(dwell_s=0, transition_s=0)
    r = run(24, d)
    assert {a["code"] for a in r["alerts"]} == {
        "acceleration",
        "handoff",
        "telemetry_gap",
    }
    assert not r["proposed_cues"]
    d = measured()
    d["legs"][1]["path_m"] = [[5, 0, 0], [5, 1, 0], [7, 1, 0]]
    assert run(24, d)["alerts"][0]["code"] == "bend"


@pytest.mark.parametrize(
    "field",
    [
        "clock",
        "first",
        "short",
        "missing",
        "node",
        "point",
        "unit",
        "offset",
        "target",
        "repeat",
    ],
)
def test_reject_bad_belt(field):
    d = measured()
    samples = d["telemetry"]["samples"]
    if field == "clock":
        samples["B1"][1]["ms"] = 5000
    if field == "first":
        samples["B2"][0]["ms"] = 1
    if field == "short":
        samples["B2"].pop()
    if field == "missing":
        del samples["B1"]
    if field == "node":
        d["legs"][0]["target"] = "other"
    if field == "point":
        d["legs"][1]["path_m"][0][1] = 1
    if field == "unit":
        samples["B1"][2]["m_s"] = -1
    if field == "offset":
        d["telemetry"]["offset_m"] = [0, 0, 0]
    if field == "target":
        d["destination"] = "other"
    if field == "repeat":
        samples["B1"][3]["ms"] = 1000
    with pytest.raises(ValueError):
        run(24, d)


def long_shots():
    d = measured()
    d.update(start_frame=0, fps="30000/1001", origin="p0", destination="p128", legs=[])
    d["telemetry"]["samples"] = {}
    t = Fraction(0)
    for i in range(128):
        key = f"s{i}"
        d["telemetry"]["samples"][key] = [
            {"ms": ms, "m_s": v}
            for ms, v in [(0, 0), (500, 1), (1000, 2), (1500, 1), (2000, 0)]
        ]
        t += 2
        d["legs"].append(
            {
                "id": key,
                "source": f"p{i}",
                "target": f"p{i + 1}",
                "path_m": [[2 * i, 0, 0], [2 * i + 2, 0, 0]],
                "start_m_s": 0,
                "end_m_s": 0,
                "dwell_s": 0.123,
                "transition_s": 0.076,
                "locked": i < 64,
                "arrive_frame": ceil(t * Fraction(30000, 1001)),
                "audio_sample": ceil(t * 48000),
            }
        )
        t += Fraction(199, 1000)
    return d


def test_sequence_no_cumulative_drift():
    d = long_shots()
    r = run(24, d)
    assert r["ok"] and all(
        a["delta_frames"] == a["delta_samples"] == 0 for a in r["segments"]
    )
    d["legs"][63]["dwell_s"] += 2
    revised = run(24, d)
    assert len(revised["proposed_cues"]) == 64 and not revised["blocked"]
    assert all(
        x["delta_samples"] == 96000 and x["delta_frames"] in (59, 60)
        for x in revised["segments"][64:]
    )


def test_logger_csv(tmp_path):
    project = measured()
    samples = project["telemetry"].pop("samples")
    csv = tmp_path / "input.csv"
    path = tmp_path / "project.json"
    path.write_text(json.dumps(project))
    csv.write_text(
        "leg,ms,m_s\n"
        + "".join(
            f"{k},{r['ms']},{r['m_s']}\n"
            for k, points in samples.items()
            for r in points
        )
    )
    before = csv.read_bytes()
    assert evaluate(path, csv)["ok"] and csv.read_bytes() == before
    csv.write_text("leg,ms,m_s\nB1,0,inf\n")
    with pytest.raises(ValueError):
        evaluate(path, csv)


def test_stationary_suffix_does_not_count_twice():
    d = long_shots()
    d["telemetry"]["samples"]["s0"].append({"ms": 2500, "m_s": 0})
    with pytest.raises(ValueError, match="停车"):
        run(24, d)
