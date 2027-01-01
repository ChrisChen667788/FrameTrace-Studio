"""Short synthetic solver trials. No plant-calibration or convergence claims."""

from copy import deepcopy
from dataclasses import replace
from math import fsum

import pytest

from frametrace import cg_refine as model
from frametrace import cg_refine_grid as grid
from frametrace import cg_refine_support as support
from frametrace.cg_fluid import Case
from frametrace.cg_refine_energy import WorkMeter
from tools import cg_refine as cli


@pytest.fixture(scope="module")
def trials():
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(model, "BASE", replace(model.BASE, frames=2))
        temporal, audits = [], []
        for hz in (480, 960):
            meter = WorkMeter()
            doc = model.study(replace(model.BASE, fluid_hz=hz), meter=meter)
            temporal.append(doc)
            audits.append(meter.report(doc))
        doc, audit = grid.refine_time()
        temporal.append(doc)
        audits.append(audit)
        spatial = [
            temporal[1],
            *(model.study(replace(model.BASE, across=n)) for n in (10, 12)),
        ]
        old = {
            "schema": "frametrace.cg.refinement-report.1",
            "short_window": False,
            "calibrated": False,
            "signed_off": False,
            "temporal": {
                "input_signatures": [
                    model.digest(temporal[0]),
                    "unused",
                    model.digest(temporal[1]),
                ]
            },
            "spatial": {"input_signatures": list(map(model.digest, spatial))},
        }
        yield old, temporal, spatial, audits


def test_only_matched_study_allowing_higher_rate():
    with pytest.raises(ValueError):
        Case(fluid_hz=1920, dem_hz=15360)
    for bad in ({"across": 10}, {"dem_hz": 7680}, {"omega": -2.25}):
        with pytest.raises(ValueError):
            model.FineTimeCase(**(vars(model.BASE) | {"fluid_hz": 1920} | bad))


def test_diagnostics_are_not_convergence(trials):
    report = grid.report(*trials)
    assert report["temporal"]["levels"] == [480, 960, 1920]
    assert report["temporal"]["initial_surface_rms_mm"] == [0, 0]
    assert all(x > 0 for x in report["spatial"]["initial_surface_rms_mm"])
    assert report["spatial"]["xyz_direction"]["log2_norm_ratio"] is None
    assert not report["convergence_proven"] and not report["signed_off"]
    for b in report["balances"]:
        peak = b["peak_interval"]
        assert peak["residual_change_j"] == pytest.approx(
            fsum(peak["delta_j"].values()), abs=1e-6
        )
        assert b["absolute_variation_j"] >= abs(b["final_j"])
        assert b["closed"] is False


def test_direction_tracks_reversal_even_when_norm_decreases():
    sign = grid._direction([2, 0], [-1, 0], True)
    assert sign == {"cosine": -1.0, "log2_norm_ratio": 1.0}
    assert grid._direction([0], [1], True) == {"cosine": None, "log2_norm_ratio": None}


def test_topology_change_at_first_refinement_is_retained(trials, monkeypatch):
    _, temporal, _, _ = trials
    real = model.deltas

    def drift(a, b):
        return real(a, b) | {"different_pairs": int(a is temporal[0])}

    monkeypatch.setattr(model, "deltas", drift)
    assert model.compare_series(temporal, "fluid_hz")["topology_stable"] is False


@pytest.mark.parametrize(
    "change",
    [
        "ledger",
        "clock",
        "scope",
        "case",
        "identity",
        "signed",
        "amount",
        "extra",
        "missing",
    ],
)
def test_observer_tampering(trials, change):
    _, temporal, _, audits = trials
    audit = deepcopy(audits[-1])
    end = audit["samples"][-1]
    if change == "ledger":
        end["cumulative_j"]["spring"] += 0.01
    elif change == "clock":
        end["t"] += 0.01
    elif change == "scope":
        audit["closed"] = True
    elif change == "case":
        audit["case_digest"] = model.digest(temporal[0])
    elif change == "identity":
        audit["max_abs_identity_error_j"] = 0.1
    elif change == "signed":
        audit["signed_off"] = True
    elif change == "amount":
        end["original_j"] = float("nan")
    elif change == "extra":
        end["cumulative_j"]["fix"] = 0
    elif change == "missing":
        audit["samples"].pop()
    with pytest.raises(ValueError):
        grid.balance(temporal[-1], audit)


def test_wrong_history_or_level_refused(trials):
    old, t, s, a = trials
    with pytest.raises(ValueError):
        grid.report(old | {"short_window": True}, t, s, a)
    with pytest.raises(ValueError):
        grid.report(old | {"spatial": {"input_signatures": []}}, t, s, a)
    with pytest.raises(ValueError):
        grid.report(old, t, s, a[::-1])
    with pytest.raises(ValueError):
        grid.report(old, t[::-1], s, a)


def test_commands_with_pinned_support_control(tmp_path, monkeypatch, trials):
    monkeypatch.setattr(cli, "storage_root", lambda: tmp_path)
    old, t, s, a = trials
    study = tmp_path / "projects" / "study"
    study.mkdir(parents=True)
    dest = study.parent / "trial"
    cli.main(["double-time", str(dest)])
    with pytest.raises(FileExistsError):
        cli.main(["double-time", str(dest)])
    cli.write(study / "refinement.json", old)
    for doc in t[:2] + s[1:]:
        cli.write(cli.files(study, doc["case"]["across"], doc["case"]["fluid_hz"]), doc)
    for doc, audit, hz in zip(t, a, grid.LEVELS, strict=True):
        folder = dest if hz == 1920 else study
        if hz != 1920:
            cli.write(study / f"audit-8-{hz}.json", audit)
        cli.write(folder / f"support-8-{hz}.json", support.experiment(doc))
    args = [str(dest), "--study", str(study), "--audits", str(study), "--support"]
    cli.main(["resolution", *args])
    cli.main(["resolution-verify", *args])
    with pytest.raises(FileExistsError):
        cli.main(["resolution", *args])
    report = cli.read(dest / "resolution-support.json")
    assert report["support"]["experiment"]["levels"] == [480, 960, 1920]
    (dest / "resolution-support.json").write_text("{}")
    with pytest.raises(ValueError, match="已变化"):
        cli.main(["resolution-verify", *args])


def test_fractures_distinguish_link_damage_from_fragmentation():
    # Three bonds join grain 0 to the remaining tetrahedron. Losing the first
    # two only damages it. Simultaneous losses must not depend on tie order.
    a = {"pair": [0, 1], "released_j": 0.25, "t": 0.1}
    b = {"pair": [0, 2], "released_j": 0.50, "t": 0.1}
    c = {"pair": [0, 3], "released_j": 0.75, "t": 0.2}
    doc = {
        "case": {"seed": 17},
        "events": [a, b, c],
        "fragments": 13,
        "energy": {"losses_j": {"rupture": 1.50}},
    }
    result = grid.fracture(doc)
    assert result == grid.fracture(doc | {"events": [b, a, c]})
    assert result["split_batches"] == result["non_split_batches"] == 1
    assert result["history"][1]["children"] == [[0], [1, 2, 3]]
    assert result["non_split_batch_work_j"] == result["split_batch_work_j"] == 0.75
    assert result["singleton_mass_fraction"] == pytest.approx(1 / 48)
    with pytest.raises(ValueError):
        grid.fracture(doc | {"fragments": 14})
