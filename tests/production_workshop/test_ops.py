"""Offline checks of the 50 workshop operations, no whole-catalog dependency."""

import csv
import io
import json
import math
from copy import deepcopy

import pytest
from PIL import Image

from frametrace.production_lab.core import checked_files, validate
from frametrace.production_workshop.ops import features

TASKS = {t.step: t for t in features()}
assert list(TASKS) == list(range(501, 551))


def operate(n, **patch):
    task = TASKS[n]
    data = task.example | patch
    original = deepcopy(data)
    validate(task, data)
    result = task.run(data)
    assert original == data
    checked_files(result.files)
    [report] = [json.loads(v) for k, v in result.files.items() if k.endswith(".json")]
    assert report["independent_acceptance"] is False
    assert report["published"] is report["dispatched"] is False
    assert report["data"] == result.data
    [csv_file] = [v for k, v in result.files.items() if k.endswith(".csv")]
    parsed = list(csv.reader(io.StringIO(csv_file.decode("utf-8-sig"))))
    assert len(parsed) == 1 + len(result.data["items"])
    assert all(len(row) == len(parsed[0]) for row in parsed)
    if 521 <= n <= 530:
        assert result.data["keep_original"] and not result.data["adopted"]
        assert not any(
            b"minimax" in v.lower() or b"seedream" in v.lower() or b"codex" in v.lower()
            for k, v in result.files.items()
            if not k.endswith(".png")
        )
    return result


def get(obj, path):
    for key in path.split("."):
        obj = obj[int(key) if key.isdecimal() else key]
    return obj


@pytest.mark.parametrize(
    ("n", "key", "value"),
    [
        (501, "matched", 1),
        (
            502,
            "mean_ndcg",
            pytest.approx((1 + 7 / math.log2(3)) / (7 + 1 / math.log2(3))),
        ),
        (503, "first_complete", "T2"),
        (504, "items.0.expected", "V2"),
        (505, "items.0.jaccard", 0.5),
        (506, "selected", ["B", "C"]),
        (507, "items.0.pair_agreement", pytest.approx(1 / 3)),
        (508, "reused", 90),
        (509, "items.0.excess_ms", 150),
        (510, "risk", 1),
        (511, "done_8h", 705),
        (512, "items.1.shared", 3),
        (513, "max_late", 3),
        (514, "items.0.business_day", "2026-03-03"),
        (515, "items.2.ids", "A"),
        (516, "items.1.p_wait", pytest.approx(4 / 9)),
        (517, "completed", ["B"]),
        (518, "extra_seconds", 6),
        (519, "gap_minutes", 3),
        (520, "items.0.quota", 5),
        (521, "area", 100),
        (522, "items.2.bright", 192),
        (523, "items.0.lost_px", 16),
        (524, "items.0.mean", 84.55),
        (525, "flagged", 0),
        (526, "undefined", 1),
        (527, "items.0.distinct_fail", 0),
        (528, "flips", 1),
        (529, "blocked", ["C"]),
        (530, "gap_days", 5),
        (531, "source_bytes", 600_000_000),
        (532, "bytes", 36_864_000),
        (533, "seconds", 8),
        (534, "excess_mbit", 150),
        (535, "saving_fen", 20),
        (536, "bytes", 144),
        (537, "minimum_fen", 80),
        (538, "expired", 2),
        (539, "extra_mib", 20),
        (540, "total_fen", 91),
        (541, "pairs", 1),
        (542, "items.0.timeline", 21),
        (543, "items.0.max_difference", 5),
        (544, "hits", 2),
        (545, "mismatched", 1),
        (546, "missing", 1),
        (547, "items.0.state", "changed"),
        (548, "mean_seconds", 50),
        (549, "items.0.machines", "M1"),
        (550, "items.0.missing", 1),
    ],
)
def test_sample(n, key, value):
    assert get(operate(n).data, key) == value


@pytest.mark.parametrize(
    ("n", "path", "value"),
    [
        (501, "spans.0.stop", 4),
        (502, "queries.0.grades.0.value", 5),
        (503, "evidence.1", "R1"),
        (
            504,
            "sources",
            [
                {"group": "G", "revision": "V1", "active": True},
                {"group": "G", "revision": "V2", "active": True},
            ],
        ),
        (505, "cases.0.before", ["A", "A"]),
        (506, "reserve", 650),
        (507, "runs.0.answers", ["A"]),
        (508, "events.2.second", 1),
        (509, "events.0.end", 700),
        (510, "items.0.answer", 1),
        (511, "lanes", 0),
        (512, "slots", 6),
        (513, "cases.0.duration", 0),
        (514, "calendar.1.date", "2026-03-07"),
        (515, "cases.1.closed", 60),
        (516, "mean_seconds", 0),
        (517, "stages.1.passed", ["Y"]),
        (518, "attempts.1.attempt", 3),
        (519, "owners.1.stop", 5),
        (520, "categories.1.weight", 0),
        (521, "box", [0, 0, 18, 10]),
        (522, "high", 30),
        (523, "zones.2.id", "wrong"),
        (524, "orders.0.seat", 2),
        (525, "difference", 0),
        (526, "ballots.1.seat", 1),
        (527, "ballots.0.aligned.C.fidelity", 101),
        (528, "again.expected", 3),
        (529, "flags.0.batch", "f" * 64),
        (530, "licenses.minimax.uses", ["review", "edit"]),
        (531, "takes.0.cameras", 0),
        (532, "passes.0.bits", 24),
        (533, "ingest", 0),
        (534, "sessions.0.start", 20),
        (535, "jobs.1.start", 19),
        (536, "maps.0.mip_levels", 5),
        (537, "offers.0.units", 0),
        (538, "needs.0.when", 12),
        (539, "steps.0.remove", ["A"]),
        (540, "shots.0.cost_fen", -1),
        (541, "new", ["B", "B"]),
        (542, "marks.1.frame", 50),
        (543, "after.0.rgb.1", 256),
        (544, "updates.0.id", "X"),
        (545, "files.0.fps_den", 0),
        (546, "names", ["PLT_0001_v001.mov", "PLT_001_v001.mov"]),
        (547, "received.0.base64", "***"),
        (548, "attempts.0.pauses", [[1, 5], [4, 7]]),
        (549, "machines.1.id", "M1"),
        (550, "events.0.station", "M3"),
    ],
)
def test_reject(n, path, value):
    task = TASKS[n]
    data = task.example
    parent, _, key = path.rpartition(".")
    obj = get(data, parent) if parent else data
    obj[int(key) if key.isdecimal() else key] = value
    with pytest.raises(ValueError):
        task.run(data)


def test_unicode_citations_do_not_guess_utf16_offsets():
    result = operate(501, sources=[{"id": "M", "body": "⚙🔍量为40吨"}])
    assert [x["verdict"] for x in result.data["items"]] == ["exact", "changed"]


def test_zero_reference_grade_is_not_zero_quality():
    r = operate(
        502,
        queries=[{"id": "Q", "grades": [{"doc": "X", "value": 0}], "ranked": ["X"]}],
    )
    assert r.data["undefined"] == 1 and r.data["mean_ndcg"] is None


def test_parallel_lanes_do_not_share_remainders():
    data = operate(511, startup_seconds=4 * 3600 - 1, case_seconds=2, cases=50).data
    assert data["done_4h"] == 0 and data["backlog_4h"] == 50 and data["done_8h"] == 50
    assert data["items"][0]["lanes_needed"] is None


def test_cutoff_without_later_dates():
    data = operate(514, calendar=[TASKS[514].example["calendar"][0]]).data
    assert data["unassigned"] == 1 and data["items"][0]["business_day"] is None


def test_stability_boundary_and_no_arrivals():
    assert operate(516).data["items"][0]["p_wait"] is None
    assert operate(516, arrivals_hour=0).data["items"][0]["p_within"] == 1


@pytest.mark.parametrize("n", [521, 522, 523, 530])
@pytest.mark.parametrize("provider", ["codex", "seedream", "minimax"])
def test_every_supplier_required(n, provider):
    d = TASKS[n].example
    for changes in (
        {"budget_fen": 35},
        {
            "candidates": {
                **d["candidates"],
                provider: {**d["candidates"][provider], "image": None},
            }
        },
        {
            "candidates": {
                **d["candidates"],
                provider: {**d["candidates"][provider], "contract": "c" * 64},
            }
        },
        {
            "licenses": {
                **d["licenses"],
                provider: {**d["licenses"][provider], "revoked": True},
            }
        },
        {"licenses": {**d["licenses"], provider: None}},
    ):
        with pytest.raises(ValueError):
            operate(n, **changes)


@pytest.mark.parametrize("n", range(524, 530))
def test_reject_missing_or_misbound_blind_seats(n):
    packet = TASKS[n].example
    with pytest.raises(ValueError):
        operate(n, ballots=packet["ballots"][:1])
    packet["pack"]["images"]["C"] = "d" * 64
    with pytest.raises(ValueError):
        operate(n, pack=packet["pack"])


def test_masks_and_crops_decode_and_hold_every_slot():
    for n, suffix, dimensions in [(521, "delta", (10, 10)), (523, "crop", (8, 16))]:
        r = operate(n)
        for slot in "ABC":
            with Image.open(io.BytesIO(r.files[f"{slot}-{suffix}.png"])) as image:
                assert image.size == dimensions
                if n == 521:
                    assert image.histogram()[255] == 100


def test_vote_redistribution_and_double_failure():
    v = TASKS[527].example["ballots"]
    v[0]["aligned"]["A"]["fidelity"] = 0
    veto = operate(527, ballots=v).data
    assert veto["single"] == 1 and veto["items"][0]["total_fail"] == 1
    assert operate(526, ballots=v).data["items"][0]["kappa"] == 0
    assert operate(525, ballots=v).data["flagged"] == 2


def test_cost_scenarios_and_tie_breaking():
    q = operate(
        537,
        target=10,
        budget_fen=2,
        offers=[{"id": "X", "units": 11, "fen": 10}, {"id": "Y", "units": 5, "fen": 5}],
    ).data
    assert q["extra_units"] == 0 and q["over_budget"] == 8
    assert q["items"][1]["count"] == 2
    assert (
        operate(
            535,
            jobs=[
                {"id": "A", "start": 0, "stop": 1},
                {"id": "B", "start": 601, "stop": 602},
            ],
            keep_alive=600,
        ).data["saving_fen"]
        < 0
    )


def test_rounding_and_limits_are_exact():
    r = operate(
        540,
        pool_fen=1,
        shots=[{"id": key, "weight": 1, "cost_fen": 0} for key in "BAC"],
    ).data
    assert [item["allocated_fen"] for item in r["items"]] == [0, 1, 0]
    assert operate(538).data["gap"] == 2


def test_handoff_readback_statuses():
    assert operate(547, received=[]).data["items"][0]["state"] == "missing"
    assert (
        operate(547, received=[{"id": "A", "base64": "QUJD"}]).data["differences"] == 0
    )
    assert (
        operate(
            548, attempts=[TASKS[548].example["attempts"][0] | {"complete": False}]
        ).data["mean_seconds"]
        is None
    )


def test_reopen_status_disambiguates_scope():
    first = TASKS[550].example["events"][0]
    other = first | {"id": "Z", "station": "M2"}
    for patch, state in [
        ({}, "same"),
        ({"output": "e" * 64}, "diverged"),
        ({"pin": "e" * 64}, "pending"),
        ({"complete": False, "output": None}, "pending"),
    ]:
        result = operate(550, events=[first, other | patch])
        assert result.data["items"][0]["state"] == state
        assert (
            json.loads(result.files["reopen-matrix.json"])["independent_acceptance"]
            is False
        )
