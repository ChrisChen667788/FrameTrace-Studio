"""Small deterministic probes, including explicit non-convergence cases."""

import copy
import math
from dataclasses import replace

import pytest

from frametrace import cg_refine as ref
from frametrace.cg_fluid import RHO, Case, simulate
from frametrace.cg_fluid_audit import diagnostics
from frametrace.mill_3d import Grain
from tools import cg_refine as cli


@pytest.mark.parametrize(
    ("across", "count", "old_n"), [(8, 240, 240), (10, 468, 500), (12, 812, 888)]
)
def test_symmetric_mass_normalization(across, count, old_n):
    system = ref.MeteredLiquid(Case(across=across, fluid_hz=960))
    assert system.initial_count == old_n and len(system.p) == count
    assert system.mass * count == pytest.approx(562.5)
    assert math.fsum(x for x, y, z in system.p) == pytest.approx(0)
    assert math.fsum(z for x, y, z in system.p) == pytest.approx(0)
    assert abs(system.mass / (RHO * system.dx**3) - 1) < 0.0025
    assert system.original_mass > 562.5 or across == 8


def test_bad_fill_refused():
    with pytest.raises(ValueError):
        ref.MeteredLiquid(Case(across=9))
    with pytest.raises(ValueError):
        ref.MeteredLiquid(Case(level=-0.5))


def test_work_components_are_independent():
    liq = ref.MeteredLiquid(Case())
    liq.forces()
    assert liq.viscosity == 0
    liq.v[0] = (1, 0, 0)
    liq.forces()
    assert liq.viscosity > 0
    _p, v = liq.bound((1, 0, 0), (2, 1, 0))
    assert liq.fluid_wall_loss == 2 * liq.mass and v == (0, 1, 0)
    g = Grain((0.95, 0, 0), (1, 0, 0), 0.06, 2900, 1)
    drive, normal, sliding, bond = ref.wall_and_contact([g], {}, Case())
    assert drive > 0 and normal > 0 and sliding > 0 and bond == 0
    stationary = replace(Case(), omega=0)
    assert ref.wall_and_contact([g], {}, stationary)[0] == 0
    g.p = (0, 0, 0)
    h = Grain((0.12, 0, 0), (0, 0, 0), 0.06, 2900, 1)
    assert ref.wall_and_contact([g, h], {(0, 1): 0.12}, stationary)[3] > 0


@pytest.fixture(scope="module")
def base():
    return ref.study(Case(frames=2))


def test_original_solver_readback(base):
    old = simulate(Case(frames=2))
    assert ref.match_source(old, base)["frames_matched"] == 2
    measured = diagnostics(old)
    assert measured["samples"] == base["observations"]
    assert base["energy"]["unattributed_before_j"] == measured["unattributed_j"]
    assert not base["energy"]["closed"] and not base["calibrated"]
    fake = copy.deepcopy(base)
    fake["samples"][-1]["xyz"][0][0] += 0.001
    with pytest.raises(ValueError, match="trajectory"):
        ref.match_source(old, fake)


@pytest.mark.parametrize(
    ("section", "item", "value"),
    [
        ("energy", "closed", True),
        ("energy", "liner_work_j", 200),
        ("energy", "storage_delta_j", 1),
        (None, "signed_off", True),
        (None, "broken", 1),
        (None, "mass_kg", 600),
        (None, "peak_cfl", 0.37),
        (None, "impulse_error_ns", 1),
        (None, "peak_density_ratio", math.nan),
        (None, "peak_overlap_m", 0.1),
    ],
)
def test_forged_caches(base, section, item, value):
    d = copy.deepcopy(base)
    (d[section] if section else d)[item] = value
    with pytest.raises(ValueError):
        ref.verify(d)


def test_time_series_mixed_axes_and_repeated_levels(base):
    b = ref.study(Case(frames=2, fluid_hz=768))
    c = ref.study(Case(frames=2, fluid_hz=960))
    result = ref.compare_series([base, b, c], "fluid_hz")
    assert not result["convergence_proven"]
    assert result["levels"] == [480, 768, 960]
    assert result["delta"][1]["mean_break_time_drift_ms"] is None
    assert len(result["delta"][0]["by_time_s_m_m"]) == 2
    with pytest.raises(ValueError, match="order"):
        ref.compare_series([base, b, base], "fluid_hz")
    with pytest.raises(ValueError, match="Confounded"):
        ref.compare_series([base, b, c], "across")


def test_topology_drift_separate_from_motion(base):
    same = ref.deltas(base, base)
    assert same["xyz_rms_mm"] == 0 and same["surface_rms_mm"] == 0
    x = base | {"events": [{"pair": [1, 2], "t": 0.01}, {"pair": [2, 3], "t": 0.02}]}
    y = base | {"events": [{"pair": [1, 2], "t": 0.02}, {"pair": [0, 3], "t": 0.03}]}
    result = ref.deltas(x, y)
    assert result["common_pairs"] == 1 and result["different_pairs"] == 2
    assert result["mean_break_time_drift_ms"] == pytest.approx(10)


def test_external_report_is_recomputed(tmp_path, monkeypatch):
    case = Case(frames=2)
    monkeypatch.setattr(ref, "BASE", case)
    src = tmp_path / "source.json"
    meta = tmp_path / "field.json"
    folder = tmp_path / "runs"
    cli.write(src, simulate(case))
    cli.write(meta, {"schema": "frametrace.cg-field.v1", "pending": ["impact_holdout"]})
    cli.sweep(folder)
    out = cli.report(folder, src, meta)
    assert out["spatial"]["levels"] == [8, 10, 12]
    assert out["field"]["pending"] == ["impact_holdout"]
    assert not cli.summary(out)["signed_off"]
    with pytest.raises(FileExistsError):
        cli.sweep(folder)
    a = cli.files(folder, 8, 480)
    b = cli.files(folder, 8, 960)
    b.write_bytes(a.read_bytes())
    with pytest.raises(ValueError, match="条目"):
        cli.report(folder, src, meta)


def test_impact_window_must_match_reference(tmp_path, monkeypatch, base):
    monkeypatch.setattr(ref, "BASE", Case(frames=2))
    monkeypatch.setattr(cli, "IMPACT_FRAMES", 2)
    folder = tmp_path / "impact"
    folder.mkdir()
    src = tmp_path / "source.json"
    meta = tmp_path / "field.json"
    cli.write(src, simulate(Case(frames=2)))
    cli.write(meta, {"schema": "frametrace.cg-field.v1", "pending": []})
    cli.write(cli.files(folder, 8, 480), base)
    altered = copy.deepcopy(base)
    altered["samples"][1]["xyz"][0][1] += 0.001
    for n, hz in cli.CASES:
        cli.write(cli.files(folder, n, hz, True), altered)
    with pytest.raises(ValueError, match="短时段"):
        cli.report(folder, src, meta, True)
