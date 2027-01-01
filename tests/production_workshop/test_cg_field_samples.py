"""Generated laboratory worksheets test arithmetic, never physical calibration."""

import csv
import json
import math

import pytest

from frametrace import cg_field as field
from frametrace import cg_field_samples as lab
from tools import cg_field as cli

WINDOW = "2025-01-01T09:00:00Z/2025-01-01T09:30:00Z"


def make(
    root,
    sample="s1",
    stage="feed",
    mass=100,
    rows=((1000, 10), (500, 20), (250, 30), (0, 40)),
    lot="lot",
    run="r1",
    method="dry_sieve",
    window=WINDOW,
):
    path = root / (sample + ".csv")
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(lab.COLUMNS)
        for aperture, retained in rows:
            writer.writerow(
                [lot, run, sample, stage, window, method, mass, aperture, retained]
            )
    return field.Source(sample, "sieve_csv", path, field.digest(path))


def test_sieve_mass_and_pan(tmp_path):
    table = lab.sieve(make(tmp_path), 0)
    assert table["recovered_g"] == "100" and table["recovery_pct"] == 100
    assert [p["passing_pct"] for p in table["points"]] == [90, 70, 40, None]
    src = make(tmp_path, mass="100.5")
    assert lab.sieve(src, 0.5)["recovery_pct"] == pytest.approx(10000 / 100.5)
    with pytest.raises(ValueError, match="回收"):
        lab.sieve(src, 0.49)


@pytest.mark.parametrize(
    "rows",
    [
        [(1000, 50), (10, 50)],
        [(1000, 50), (1000, 30), (0, 20)],
        [(10, 30), (100, 60), (0, 10)],
        [(10, -1), (0, 101)],
        [(100, 0), (0, 0)],
        [(1, "NaN"), (0, 100)],
    ],
)
def test_reject_invalid_dry_sieves(tmp_path, rows):
    with pytest.raises(ValueError):
        lab.sieve(make(tmp_path, rows=rows), 1)


def test_no_sample_substitution(tmp_path):
    src = make(tmp_path)
    src.path.write_text(src.path.read_text().replace("s1", "s2", 1))
    with pytest.raises(ValueError, match="混入"):
        lab.sieve(src, 1)
    with pytest.raises(ValueError):
        lab.sieve(make(tmp_path, method="wet_sieve"), 1)
    with pytest.raises(ValueError):
        lab.sieve(make(tmp_path, window="2025-04-01/2025-04-02"), 1)


def test_percentile_bracket_and_plateau(tmp_path):
    curve = lab.sieve(make(tmp_path), 0)
    assert lab.percentile(curve, 80)["um"] == pytest.approx(math.sqrt(500 * 1000))
    assert lab.percentile(curve, 40) == {"um": 250, "method": "sieve"}
    assert lab.percentile(curve, 10)["um"] is None
    plateau = lab.sieve(make(tmp_path, rows=((200, 20), (100, 0), (0, 80))), 0)
    assert lab.percentile(plateau, 80)["range_um"] == [100, 200]
    assert lab.percentile(plateau, 80)["um"] is None


def test_single_point_and_passing(tmp_path):
    curve = lab.sieve(make(tmp_path), 0)
    assert lab.passing(curve, 250)["passing_pct"] == 40
    assert lab.passing(curve, math.sqrt(250 * 500))["passing_pct"] == pytest.approx(55)
    assert lab.passing(curve, 2000)["passing_pct"] is None
    lone = lab.sieve(make(tmp_path, rows=((100, 40), (0, 60))), 0)
    assert lab.percentile(lone, 80)["um"] is None
    assert lab.passing(lone, 99)["passing_pct"] is None


def test_split_samples_are_mass_weighted(tmp_path):
    a = lab.sieve(make(tmp_path, "sample-a", rows=((100, 20), (0, 80))), 0)
    b = lab.sieve(make(tmp_path, "sample-b", mass=300, rows=((100, 180), (0, 120))), 0)
    pooled = lab.pool([a, b])
    assert pooled["initial_g"] == "400"
    assert lab.passing(pooled, 100)["passing_pct"] == 50
    with pytest.raises(ValueError, match="重复"):
        lab.pool([a, a])
    with pytest.raises(ValueError, match="筛组"):
        lab.pool([a, lab.sieve(make(tmp_path, "sample-c"), 0)])
    with pytest.raises(ValueError, match="边界"):
        lab.pool([a, b | {"lot": "other"}])


def test_matching_feed_and_product(tmp_path):
    a = lab.sieve(make(tmp_path, "a", "feed"), 0)
    b = lab.sieve(
        make(tmp_path, "b", "product", rows=((1000, 0), (500, 10), (250, 20), (0, 70))),
        0,
    )
    pair = lab.reduction(a, b)
    assert pair["reduction_ratio"] == pytest.approx(2)
    assert pair["delta_passing_pp"][0] == {"aperture_um": 250, "delta_pp": 30}
    for edit in [
        {"lot": "wrong"},
        {"stage": "drop"},
        {"window": "other"},
        {"method": "other"},
        {"sample_ids": ["a"]},
    ]:
        with pytest.raises(ValueError):
            lab.reduction(a, b | edit)
    with pytest.raises(ValueError):
        lab.reduction(b, a)


def specimen(root, i, height, pct, **change):
    name = f"test{i}"
    record = {
        "lot": "lot",
        "run": "run" + name,
        "sample": name,
        "window": WINDOW,
        "protocol": "fixture",
        "top_size_um": 1000,
        "hammer_kg": 1,
        "height_m": height,
        "dry_mass_g": "100",
        "drops": 1,
    }
    sieve = make(
        root, name, "drop", run=record["run"], rows=((100, 100 - pct), (0, pct))
    )
    path = root / (name + ".json")
    path.write_text(json.dumps(record | change))
    test = field.Source("drop" + name, "drop_record", path, field.digest(path))
    return sieve, test


def trial(root, *args, **kw):
    src, test = specimen(root, *args, **kw)
    return lab.drop(lab.sieve(src, 0), test)


def test_impact_protocol_and_units(tmp_path):
    row = trial(tmp_path, 1, 1, 15)
    assert row["ideal_energy_j"] == pytest.approx(9.80665)
    assert row["specific_j_per_kg"] == pytest.approx(98.0665)
    assert row["t10_pct"] == 15
    for wrong in [
        {"drops": 2},
        {"dry_mass_g": "110"},
        {"sample": "wrong"},
        {"window": "wrong"},
        {"top_size_um": 1500},
    ]:
        with pytest.raises(ValueError):
            trial(tmp_path, 1, 1, 15, **wrong)


def series(root):
    return [trial(root, i, i // 2 + 1, (i // 2 + 1) * 10 + i % 2 * 2) for i in range(6)]


def test_replicates_and_monotonicity(tmp_path):
    training = series(tmp_path)
    knots = lab.response(training)
    assert [r["mean_t10"] for r in knots] == [11, 21, 31]
    assert knots[0]["sd_pp"] == pytest.approx(math.sqrt(2))
    with pytest.raises(ValueError):
        lab.response(training[:-1])
    with pytest.raises(ValueError, match="倒置"):
        lab.response([training[0] | {"t10_pct": 100}, *training[1:]])
    with pytest.raises(ValueError):
        lab.response([training[0] | {"protocol": "different"}, *training[1:]])


def test_independent_holdout(tmp_path):
    training = series(tmp_path)
    validation = [trial(tmp_path, 7, 1.5, 15)]
    score = lab.holdout(training, validation, 2)
    assert score["within_limit"] and score["mae_pp"] == pytest.approx(1)
    assert not lab.holdout(training, validation, 0.5)["within_limit"]
    assert score["bond_threshold"] is None
    for invalid in [
        [],
        [training[0]],
        [trial(tmp_path, 8, 4, 50)],
        [validation[0] | {"run": training[0]["run"]}],
        [validation[0] | {"lot": "other"}],
    ]:
        with pytest.raises(ValueError):
            lab.holdout(training, invalid, 1)


def test_full_lab_replay(tmp_path):
    src = []
    checks = []

    def add(s):
        src.append(
            {"id": s.id, "kind": s.kind, "file": s.path.name, "sha256": s.sha256}
        )

    for i in range(7):
        pair = specimen(
            tmp_path,
            i,
            i // 2 + 1 if i < 6 else 1.5,
            10 * (i // 2 + 1) if i < 6 else 15,
        )
        add(pair[0])
        add(pair[1])
        checks.extend(
            [
                {
                    "id": f"grain{i}",
                    "op": "sieve",
                    "args": {"source": pair[0].id, "recovery_tolerance_pct": 0},
                },
                {
                    "id": f"trial{i}",
                    "op": "impact",
                    "args": {"source": pair[1].id, "sample": f"grain{i}"},
                },
            ]
        )
    checks.append(
        {
            "id": "score",
            "op": "holdout",
            "args": {
                "training": [f"trial{i}" for i in range(6)],
                "validation": ["trial6"],
                "max_error_pp": 1,
            },
        }
    )
    case = tmp_path / "case.json"
    case.write_text(
        json.dumps(
            {"schema": cli.SCHEMA, "case": "fixture", "sources": src, "checks": checks}
        )
    )
    report = tmp_path / "result.json"
    assert cli.run(case, report) == cli.run(case, report, verify=True)
    original = json.loads(report.read_bytes())
    assert "impact_holdout" not in original["pending"]
    assert (
        original["independent_acceptance"] is False
        and not original["simulation_updates"]
    )
    (tmp_path / src[0]["file"]).write_bytes(b"tamper")
    with pytest.raises(ValueError, match="摘要"):
        cli.run(case, report, verify=True)


def test_design_comparison(tmp_path):
    c = lab.sieve(make(tmp_path, stage="overflow"), 0)

    def compare(aperture):
        refs = {"s": c, "spec": {"sieve_um": aperture, "passing_percent": 60}}
        return cli._check(
            "compare_grading",
            {"sample": "s", "spec": "spec"},
            None,
            lambda k, *ops: refs[k],
        )

    assert compare(500)["delta_vs_design_pp"] == 10
    assert compare(333)["method"] == "log_interpolation"
    assert compare(75)["delta_vs_design_pp"] is None
    c["stage"] = "product"
    with pytest.raises(ValueError):
        compare(500)
