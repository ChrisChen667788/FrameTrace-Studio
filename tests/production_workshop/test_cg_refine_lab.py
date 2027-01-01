"""Numerical fixtures only. No original trial reports or samples included."""

import csv
import json

import pytest

from frametrace import cg_refine_lab as lab
from frametrace.cg_field import Source, digest
from frametrace.cg_field_samples import COLUMNS, sieve
from tools.cg_refine import blank, write

WINDOW = "2026-12-25T09:00:00Z/2026-12-25T10:00:00Z"
LIMITS = {"force_n": 0.01, "travel_mm": 0.0001, "mass_g": 0.001, "max_gap_s": 0.01}


def table(folder, uid, kind, columns, rows):
    path = folder / (uid + ".csv")
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        writer.writerows(rows)
    return Source(uid, kind, path, digest(path))


def grain(folder, uid, stage="drop", t10=20, run="r1", coarse=10):
    return table(
        folder,
        uid,
        "sieve_csv",
        COLUMNS,
        [
            ["l1", run, uid, stage, WINDOW, "dry_sieve", "100", size, mass]
            for size, mass in zip(
                (2000, 1000, 500, 0), (coarse, 100 - coarse - t10, t10, 0), strict=True
            )
        ],
    )


def loop(
    folder,
    uid,
    sample,
    run,
    kind,
    scale,
    device="meter",
    travel=(0, 1, 2, 1, 0),
    step=0.001,
):
    values = (
        (0, 1000 * scale, 400, 100, 0) if kind == "impact" else (0, 100, 150, 50, 0)
    )
    return table(
        folder,
        uid,
        kind + "_trace",
        lab.TRACE,
        [
            [run, sample, device, kind, i * step, x, f]
            for i, (x, f) in enumerate(zip(travel, values, strict=True))
        ],
    )


def single(folder, n=1, level=1, t10=10):
    uid = f"s{n}"
    run = f"r{n}"
    p = folder / f"d{n}.json"
    write(
        p,
        {
            "lot": "l1",
            "run": run,
            "sample": uid,
            "window": WINDOW,
            "protocol": "p",
            "top_size_um": 10000,
            "hammer_kg": 2,
            "height_m": 0.5,
            "dry_mass_g": "100",
            "drops": 1,
        },
    )
    return {
        "sieve": grain(folder, uid, t10=t10, run=run),
        "drop": Source(f"d{n}", "drop_record", p, digest(p)),
        "impact": loop(folder, f"i{n}", uid, run, "impact", level),
        "blank": loop(folder, f"b{n}", uid, run, "blank", level),
    }


def descriptor(src):
    return {"id": src.id, "kind": src.kind, "file": src.path.name, "sha256": src.sha256}


@pytest.fixture()
def manifest(tmp_path):
    sources = []
    trials = []
    for n, (level, t10) in enumerate(
        [(1, 9), (1, 11), (2, 19), (2, 21), (3, 29), (3, 31), (1.5, 15)], 1
    ):
        bundle = single(tmp_path, n, level, t10)
        sources.extend(map(descriptor, bundle.values()))
        trials.append(
            dict(
                role="train" if n < 7 else "holdout",
                level=f"e{level}",
                **{k: v.id for k, v in bundle.items()},
            )
        )
    a = grain(tmp_path, "feed", "feed", 15, run="pair")
    b = grain(tmp_path, "out", "product", 65, run="pair")
    sources.extend(map(descriptor, (a, b)))
    doc = {
        "sources": sources,
        "trials": trials,
        "limits": LIMITS,
        "feed_product": {"feed": a.id, "product": b.id},
        "recovery_pct": 0,
        "max_error_pp": 2,
    }
    p = tmp_path / "in.json"
    write(p, doc)
    return p


def test_end_to_end_pinned_holdout(manifest):
    result = lab.evaluate(manifest)
    assert (
        len(result["sources"]) == 30
        and not result["signed_off"]
        and not result["calibrated"]
    )
    assert result["simulation_updates"] == []
    grading = result["grading"]
    assert (
        1
        < grading["ratio_bounds"][0]
        < grading["reduction_ratio"]
        < grading["ratio_bounds"][1]
    )
    trial = result["trials"]["train"][0]
    assert trial["impact"]["input_j"] == pytest.approx(1.2)
    assert trial["impact"]["returned_j"] == pytest.approx(0.3)
    assert trial["corrected_j"] == pytest.approx(0.85)
    assert trial["bounds_j_per_kg"][0] < 8.5 < trial["bounds_j_per_kg"][1]
    score = result["response"]
    assert score["bond_threshold"] is None and score["bounded_match"]
    assert score["mean_error_pp"] == pytest.approx(0)
    assert score["checks"][0]["worst_pp"] > 1
    assert score["knots"][0]["sd_pp"] == pytest.approx(2**0.5)


def test_holdout_not_a_free_pass(manifest):
    training, holdout = lab.evaluate(manifest)["trials"].values()
    r = lab.score(training, holdout, 1)
    assert r["nominal_match"] and not r["bounded_match"]
    with pytest.raises(ValueError, match="重复"):
        lab.score(training, training[:1], 1)
    with pytest.raises(ValueError, match="外推"):
        lab.score(training, [holdout[0] | {"corrected_j_per_kg": 42}], 1)
    training[0]["bounds_j_per_kg"][1] = 19
    with pytest.raises(ValueError, match="交叠"):
        lab.score(training, holdout, 1)


def test_malformed_or_substituted_manifest(manifest):
    d = json.loads(manifest.read_text())
    d["trials"][2]["impact"] = d["trials"][0]["impact"]
    path = manifest.with_name("copy.json")
    write(path, d)
    with pytest.raises(ValueError, match="复用"):
        lab.evaluate(path)
    (manifest.parent / "b3.csv").write_text("tampered")
    with pytest.raises(ValueError, match="摘要"):
        lab.evaluate(manifest)


def test_worksheet_requires_unique_links(tmp_path):
    row = descriptor(grain(tmp_path, "s"))
    with pytest.raises(ValueError, match="重复"):
        lab.inventory(tmp_path, [row, row | {"id": "alias"}])
    with pytest.raises(ValueError, match="格式"):
        lab.inventory(tmp_path, [row | {"file": "../ref.csv"}])
    blank(tmp_path / "new")
    with pytest.raises(ValueError, match="原件"):
        lab.evaluate(tmp_path / "new/intake.json")
    with pytest.raises(FileExistsError):
        blank(tmp_path / "new")


def test_size_uncertainty_does_not_extrapolate(tmp_path):
    s = sieve(grain(tmp_path, "x", coarse=20), 0)
    assert lab.size_band(s, 0)["d80"]["bounds_um"] == [2000, 2000]
    assert lab.size_band(s, 1)["d80"]["bounds_um"] is None
    with pytest.raises(ValueError, match="回收"):
        lab.size_band(s, 100)


@pytest.mark.parametrize(
    ("opts", "error"),
    [
        ({"step": 0}, "逆序"),
        ({"step": 0.1}, "中断"),
        ({"travel": (0, 1, 0, 1, 0)}, "单次"),
        ({"device": "other"}, "设备"),
        ({"travel": (0, 1, 2.5, 1, 0)}, "行程"),
    ],
)
def test_bad_instrument_traces(tmp_path, opts, error):
    b = single(tmp_path)
    bad = loop(tmp_path, "bad", "s1", "r1", "blank", 1, **opts)
    with pytest.raises(ValueError, match=error):
        lab.drop_loss(sieve(b["sieve"], 0), b["drop"], b["impact"], bad, "l1", LIMITS)


@pytest.mark.parametrize(("energy", "error"), [(20, "加载功"), (0.15, "不可区分")])
def test_energy_bounds(tmp_path, energy, error):
    b = single(tmp_path, level=energy)
    with pytest.raises(ValueError, match=error):
        lab.drop_loss(
            sieve(b["sieve"], 0), b["drop"], b["impact"], b["blank"], "l1", LIMITS
        )


def test_lab_cli_roundtrip_resists_changed_limits(manifest, monkeypatch):
    import sys

    from tools import cg_refine as cli

    target = manifest.parent / "report.json"
    monkeypatch.setattr(cli, "storage_root", lambda: None)
    monkeypatch.setattr(
        sys, "argv", ["runner", "lab", str(target), "--manifest", str(manifest)]
    )
    cli.main()
    sys.argv[1] = "lab-verify"
    cli.main()
    data = json.loads(manifest.read_text())
    data["recovery_pct"] = 0.1
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="复算"):
        cli.main()


def test_holdout_can_span_middle_knot_but_never_extrapolates(manifest):
    train, validation = lab.evaluate(manifest)["trials"].values()
    report = lab.score(train, validation, 1)
    a, b, c = report["knots"]
    row = validation[0] | {
        "corrected_j_per_kg": b["energy"],
        "bounds_j_per_kg": b["energy_range"],
    }
    checked = lab.score(train, [row], 1)["checks"][0]
    low, high = checked["predicted_range_pct"]
    assert low <= b["response_range"][0] and high >= b["response_range"][1]
    assert checked["worst_pp"] >= checked["error_pp"]
    outside = row | {"bounds_j_per_kg": [a["energy_range"][0], c["energy_range"][1]]}
    invalid = lab.score(train, [outside], 100)
    assert not invalid["bounded_match"] and invalid["checks"][0]["worst_pp"] is None
    with pytest.raises(ValueError, match="误差范围"):
        lab.score(train, [row | {"t10_bounds_pct": [100, 0]}], 100)


def test_uncertain_measured_response_extreme_at_internal_knot():
    # The middle point has the largest upper bound, although nominal response
    # means increase. Evaluating only the two query endpoints misses this peak.
    knots = [
        {"energy_range": [1, 2], "response_range": [2, 3]},
        {"energy_range": [4, 5], "response_range": [4, 17]},
        {"energy_range": [7, 8], "response_range": [9, 10]},
    ]
    assert lab._prediction_range(knots, [3, 6]) == pytest.approx([2 + 2 / 3, 17])
    assert lab._prediction_range(knots, [1, 3]) is None
    assert lab._prediction_range(knots, [5, 8]) is None
