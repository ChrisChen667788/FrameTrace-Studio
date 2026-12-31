"""Independent checks for the local operations sheets and their exported artifacts."""

import base64
import csv
import io
import json
import math
from copy import deepcopy
from hashlib import sha256

import pytest
from PIL import Image, PngImagePlugin

from frametrace.production_lab.core import checked_files, registry, validate
from frametrace.production_plus.ops import features

TASKS = {t.step: t for t in features()}


def run(step, **overrides):
    task = TASKS[step]
    d = {**task.example, **overrides}
    old = deepcopy(d)
    validate(task, d)
    result = task.run(d)
    assert d == old
    checked_files(result.files)
    name = next(n[:-4] for n in result.files if n.endswith(".csv"))
    rows = list(
        csv.reader(io.StringIO(result.files[name + ".csv"].decode("utf-8-sig")))
    )
    assert rows and all(len(row) == len(rows[0]) for row in rows)
    packet = json.loads(result.files[name + ".json"])
    assert packet["data"] == result.data
    assert packet["summary"] == result.summary
    assert not any(
        packet[k] for k in ("dispatched", "published", "independent_acceptance")
    )
    return result


def at(obj, path):
    for key in path.split("."):
        obj = obj[int(key) if key.isdigit() else key]
    return obj


def test_complete():
    assert list(TASKS) == list(range(351, 401))
    assert len({t.run for t in TASKS.values()}) == 50
    titles = {t.title for t in TASKS.values()}
    assert len(titles) == 50
    assert not titles.intersection(t.title for t in registry().values())


@pytest.mark.parametrize(
    ("step", "key", "expected"),
    [
        (351, "delta", 0.5),
        (352, "review", ["E1"]),
        (353, "macro_recall", 0.25),
        (354, "matrix", [[1, 0, 0], [1, 0, 0], [0, 0, 0]]),
        (355, "brier", 0.03125),
        (356, "mix_pp", 9),
        (357, "frontier", ["M1"]),
        (358, "bars.0.high", 0.2775327999),
        (359, "zero_px", 1000),
        (360, "points.1.segment", None),
        (361, "traces.0.missing", "check"),
        (362, "stations.0.wait_minutes", 6),
        (363, "overlaps", [{"first": "G1", "second": "G2", "start": 30, "end": 40}]),
        (364, "groups.0.delta", 10),
        (365, "items.0.excess_billed", 1),
        (366, "shortage", 2),
        (367, "cases.0.deadline", 110),
        (368, "bands.1.state", "overlap"),
        (369, "review", [{"row": 3, "size": 1}]),
        (370, "trapped", ["B"]),
        (371, "estimate_fen", 48),
        (372, "blocked", 3),
        (373, "pack.round_no", 1),
        (374, "columns.2.end", 96),
        (375, "orders.1.first", "C"),
        (376, "aligned.B.fidelity", 93),
        (377, "issues.0.reports", 2),
        (378, "scenarios.1.low", 83.75),
        (379, "pairs.0.right", 2),
        (380, "review_slot", "B"),
        (381, "milli_fen", 82500),
        (382, "intervals.1.short", 1),
        (383, "pending", ["T"]),
        (384, "overlap", 500),
        (385, "makespan_ms", 70),
        (386, "best", [2]),
        (387, "frames.0.variants", 2),
        (388, "collisions.0.ids", "F1 F2"),
        (389, "links.0.candidate", "B"),
        (390, "checks.0.state", "binary"),
        (391, "sources.0.remaining_days", -7),
        (392, "claims.0.support", 1),
        (393, "spans.0.characters", 4),
        (394, "selection.1.id", "C"),
        (395, "works.0.short", 1),
        (396, "revisit", ["I1"]),
        (397, "variants.0.state", "stale"),
        (398, "packs.0.remove", "A"),
        (399, "short_frames", 50),
        (400, "stage", "hold"),
    ],
)
def test_expected(step, key, expected):
    result = run(step)
    assert at(result.data, key) == expected
    # Reopening a stored document may reorder object keys.
    replay = json.loads(json.dumps(TASKS[step].example, sort_keys=True))
    assert run(step, **replay) == result


@pytest.mark.parametrize(
    ("step", "path", "bad"),
    [
        (351, "pairs.0.after", 1),
        (352, "items.1.split", "train"),
        (353, "queries.0.ranked", ["D1", "D1"]),
        (354, "cases.0.truth", "D"),
        (355, "records.0.permille", 1001),
        (356, "segments.1.n0", 0),
        (357, "models.0.benchmark", "V0"),
        (358, "samples.0.hits", 11),
        (359, "values.0.value", 65),
        (360, "samples.0.second", 11),
        (361, "required.1", "close"),
        (362, "events.1.enter", 9),
        (363, "grants.0.end", 0),
        (364, "lines.0.minor", 1.2),
        (365, "received.1.id", "B"),
        (366, "lots.0.held", 6),
        (367, "shifts.1.start", 59),
        (368, "rules.1.hi", 1001),
        (369, "cases.1.id", "P1"),
        (370, "edges.1.source", "C"),
        (371, "rates.minimax.base_fen", 5),
        (372, "licenses.codex.until", "2025-12-31"),
        (373, "candidates.seedream.slot", "C"),
        (374, "crop.2", 15),
        (375, "first.0", "C"),
        (376, "cards.0.sha256", "0" * 64),
        (377, "marks.1.seat", 1),
        (378, "ratings.A.light", 101),
        (379, "ballots.1.seat", 1),
        (380, "ballots.0.batch", "0" * 64),
        (381, "hours", 5),
        (382, "jobs.1.end", 5),
        (383, "returns.0.epoch", 3),
        (384, "tiles.1.x0", -1),
        (385, "workers.1.ms_per_frame", 0),
        (386, "intervals.2", 2),
        (387, "observations.0.recipe", "e" * 64),
        (388, "entries.0.name", "../x"),
        (389, "pool.0.allowed", "false"),
        (390, "required.0.digest", "x"),
        (391, "sources.0.observed", "2026-04-02"),
        (392, "citations.1.claim", "C3"),
        (393, "body", "changed"),
        (394, "items.2.id", "A"),
        (395, "reviews.1.seat", "U1"),
        (396, "tests.0.issue", "I9"),
        (397, "assets.0.language", "fr"),
        (398, "packs.0.assets.0", "C"),
        (399, "windows.1.end", 110),
        (400, "reports.1.evidence", "b" * 64),
    ],
)
def test_negative(step, path, bad):
    d = TASKS[step].example
    prefix, _, key = path.rpartition(".")
    container = at(d, prefix) if prefix else d
    container[int(key) if key.isdigit() else key] = bad
    with pytest.raises(ValueError):
        run(step, **d)


def test_empty_denominators_and_composition():
    assert (
        run(351, pairs=[{"id": "a", "before": None, "after": None}]).data["delta"]
        is None
    )
    assert run(354).data["classes"][-1]["f1"] is None
    assert run(355).data["ece"] == 0.125
    summary = run(356).data
    assert math.isclose(
        (summary["current"] - summary["baseline"]) * 100,
        summary["mix_pp"] + summary["within_pp"],
    )
    assert run(360).data["points"][2] == {"second": 20, "value": 0, "segment": 2}


def test_no_raw_text_in_suppressed_outputs():
    items = TASKS[352].example["items"]
    for r in items:
        r["question"] = "mask-me"
    assert b"mask-me" not in b"".join(run(352, items=items).files.values())
    result = run(393)
    assert result.files["masked.txt"].decode() == "样例代号 ████"
    assert b"ABCD" not in b"".join(result.files.values())
    assert b"P3" not in b"".join(run(369).files.values())


def test_process_edges_and_closed_stock():
    grants = TASKS[363].example["grants"]
    grants[1]["start"] = 40
    assert run(363, grants=grants).data["overlaps"] == []
    lots = TASKS[366].example["lots"]
    assert run(366, lots=lots[::-1]).data["allocations"][0]["lot"] == "B1"
    assert run(367, cases=[{"id": "x", "open": 70, "close": 80, "limit": 10}]).data[
        "cases"
    ][0] == {"id": "x", "elapsed": 0, "off_shift": 10, "over": 0, "deadline": 100}
    assert run(370).data["unreachable"] == ["D"]


@pytest.mark.parametrize("step", range(373, 381))
def test_blind_outputs(step):
    result = run(step)
    assert result.data["adopted"] is False and result.data["keep_original"] is True
    exported = b"".join(result.files.values()).lower()
    for word in (b"codex", b"minimax", b"seedream", b"cost_fen", b"cap_fen"):
        assert word not in exported


def test_anonymous_pixels_and_meta():
    source = TASKS[373].example["candidates"]
    raw = base64.b64decode(source["codex"]["image"].split(",")[1])
    buffer = io.BytesIO()
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Author", "private-name")
    with Image.open(io.BytesIO(raw)) as im:
        im.save(buffer, format="PNG", pnginfo=metadata)
    source["codex"]["image"] = (
        "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
    )
    result = run(373, candidates=source)
    assert b"private-name" not in b"".join(result.files.values())
    for s, h in result.data["pack"]["images"].items():
        assert sha256(result.files[s + ".png"]).hexdigest() == h
    with Image.open(io.BytesIO(run(374).files["details.png"])) as im:
        assert im.size == (96, 32)
        assert im.getpixel((0, 0)) != im.getpixel((32, 0))


@pytest.mark.parametrize("step", [373, 374, 380])
@pytest.mark.parametrize(
    "failure", ["missing", "revoked", "expired", "no_edit", "no_license"]
)
def test_block_without_export(step, failure):
    d = TASKS[step].example
    if failure == "missing":
        d["candidates"]["minimax"]["image"] = None
    elif failure == "revoked":
        d["licenses"]["seedream"]["revoked"] = True
    elif failure == "expired":
        d["as_of"] = "2027-01-01"
    elif failure == "no_edit":
        d["licenses"]["codex"]["uses"] = ["review"]
    else:
        d["licenses"]["codex"] = None
    result = run(step, **d)
    assert result.data["status"] == "hold" and result.data["review_slot"] is None
    assert not any(n.endswith(".png") for n in result.files)


@pytest.mark.parametrize(
    ("path", "bad"),
    [
        ("budget_fen", 35),
        ("scene.camera", "俯视"),
        ("candidates.codex.cost_fen", 13),
        ("candidates.minimax.cap_fen", 13),
        ("round_no", 2),
        ("pack.images.A", "a" * 64),
        (
            "candidates.seedream.image",
            TASKS[380].example["candidates"]["codex"]["image"],
        ),
    ],
)
def test_no_drift_or_overrun(path, bad):
    d = TASKS[380].example
    prefix, _, key = path.rpartition(".")
    target = at(d, prefix) if prefix else d
    target[key] = bad
    with pytest.raises(ValueError):
        run(380, **d)


@pytest.mark.parametrize("slot", "ABC")
def test_no_fixed_choice(slot):
    votes = TASKS[380].example["ballots"]
    for vote in votes:
        vote["aligned"][slot]["fidelity"] = 100
    assert run(380, ballots=votes).data["review_slot"] == slot


def test_missing_ties_division_and_cycles():
    votes = TASKS[380].example["ballots"]
    assert run(380, ballots=votes[:1]).data["review_slot"] is None
    votes[0]["aligned"]["A"]["fidelity"] = 93
    assert run(380, ballots=votes).data["status"] == "tie"
    votes[0]["aligned"]["A"]["fidelity"] = 100
    assert run(380, ballots=votes).data["review_slot"] is None
    votes.append(dict(deepcopy(votes[0]), seat=3))
    for vote, order in zip(votes, ["ABC", "BCA", "CAB"], strict=True):
        for s, v in zip(order, [100, 90, 80], strict=True):
            vote["aligned"][s]["fidelity"] = v
    assert run(379, expected=3, ballots=votes).data["cycle"] is True
    assert run(380, expected=3, ballots=votes).data["review_slot"] is None


def test_render_capacity_and_ambiguity():
    assert run(381, prices=[10, 10, 10]).data["best_starts"] == [0, 1]
    assert run(384).data["gap"] == 500
    for n in range(1, 24):
        plan = run(385, frames=n).data
        t = plan["makespan_ms"]
        assert (t - 1) // 10 + (t - 1) // 20 < n <= t // 10 + t // 20
        a, b = plan["ranges"]
        assert a["start"] == 0 and a["end"] == b["start"] and b["end"] == n
    pool = TASKS[389].example["pool"]
    pool[0]["allowed"] = True
    entry = run(389, pool=pool).data["links"][0]
    assert entry["state"] == "ambiguous" and entry["candidate"] is None


def test_delivery_never_signs():
    items = TASKS[394].example["items"]
    assert run(394, items=items[::-1]) == run(394)
    result = run(400, open_issues=[]).data
    assert result["stage"] == "manual_review"
    assert not result["signed"] and not result["published"]
    reports = TASKS[400].example["reports"]
    reports[0]["release"] = "1" * 64
    assert run(400, reports=reports, open_issues=[]).data["blocked"] == ["picture"]
