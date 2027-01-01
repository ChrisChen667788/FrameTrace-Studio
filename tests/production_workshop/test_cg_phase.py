"""Independent local experiments, without renderer, external measurements or cloud."""

from dataclasses import replace
from itertools import product
from math import fsum, hypot, pi

import pytest

from frametrace import cg_fluid as sph
from frametrace import cg_phase as phase
from frametrace.cg_phase_surface import layers
from frametrace.mill_3d import ZERO, Grain
from tools import cg_phase as cli


@pytest.mark.parametrize("omega", [-2.0, 0.0, 2.0])
def test_liner_friction_sign_and_energy(omega):
    case = replace(sph.Case(), omega=omega)
    water = phase.PhaseLiquid(case, 0.2)
    p, v = water.bound((1.01, 0.0, 0.0), (1, 0, 0))
    assert v == pytest.approx((0, 0.1 * omega, 0))
    assert p == (1 - 0.5 * water.dx, 0, 0)
    assert water.motor_work - water.slip_loss == pytest.approx(
        0.5 * water.mass * hypot(*v) ** 2
    )
    assert water.slip_loss >= 0 and water.peak_balance < 1e-12
    assert water.bound((1.01, 0, 0), (-0.1, 0.5, 0.0))[1] == (-0.1, 0.5, 0.0)


def test_cap_and_rim_only_alter_valid_tangents():
    liq = phase.PhaseLiquid(sph.Case(omega=2), 0.5)
    assert liq.bound((0.1, 0, 0.6), (0, 0, 1))[1] == pytest.approx((0, 0.2, 0))
    assert liq.bound((1, 0, 0.6), (1, 0, 1))[1] == pytest.approx((0, 0.5 * 2**0.5, 0))
    before = liq.motor_work
    liq.bound((1, 0, 0), (2, 3, 0))
    assert liq.motor_work < before
    assert liq.peak_balance < 1e-12


@pytest.mark.parametrize("shells", [1, 2])
def test_spherical_rule_and_partial_fill(shells):
    rule = phase.quadrature(shells)
    assert fsum(w for _, w in rule) == pytest.approx(1)
    for i in range(3):
        assert fsum(p[i] * w for p, w in rule) == pytest.approx(0)
        assert fsum(p[i] ** 2 * w for p, w in rule) == pytest.approx(0.2)
    liquid = phase.PhaseLiquid(sph.Case(drag=0), shells=shells)
    h = liquid.dx
    liquid.p = [
        tuple((v + 0.5) * h for v in idx) for idx in product(range(-4, 4), repeat=3)
    ]
    origin = Grain(ZERO, ZERO, h, 2900, 0)
    full, weights = phase.immersed(liquid, origin, shells)
    assert full == pytest.approx(1, abs=0.01)
    assert fsum(w for i, w in weights) == pytest.approx(1)
    liquid.p = [p for p in liquid.p if p[1] < 0]
    half, _ = phase.immersed(liquid, origin, shells)
    assert half == pytest.approx(0.5, abs=0.01)
    origin.p = (0, 0.9, 0)
    assert phase.immersed(liquid, origin, shells) == (0, [])


def test_volume_reaction_for_partial_and_dry_bodies():
    liq = phase.PhaseLiquid(sph.Case(drag=0), shells=2)
    grain = Grain((0, -0.48, 0), ZERO, 0.07, 2900, 0)
    wet, _ = phase.immersed(liq, grain, 2)
    assert 0 < wet < 1
    lift = liq.couple(grain)
    expected = 4 * pi * grain.r**3 / 3 * wet * sph.RHO * sph.G * liq.dt
    assert lift[1] == pytest.approx(expected)
    assert liq.momentum() == pytest.approx((0, -expected, 0))
    assert grain.v[1] * grain.mass == pytest.approx(expected)
    grain.p = (0, 0.9, 0)
    assert liq.couple(grain) == ZERO


@pytest.mark.parametrize(
    "mu,shells", [(1.1, 1), (-0.1, 2), (float("nan"), 1), (0, 3), (0, True)]
)
def test_bad_trial_controls(mu, shells):
    with pytest.raises(ValueError):
        phase.PhaseLiquid(sph.Case(), mu, shells)


def test_layer_intersections_retain_void_and_connectivity():
    h = 0.125
    # Ray indices lie at cell centres. Two disjoint balls leave a known gap.
    x = z = 1 / 48
    top, bottom = (x, 0.25, z), (x, -0.25, z)
    pair = layers([top, bottom], h, radius_h=1)
    assert pair["components"] == 2 and pair["different_components"] > 0
    assert pair["same_component_return"] == 0
    assert [s[1:3] for s in pair["segments"] if s[0] == 12 * 48 + 24] == [
        [-0.375, -0.125],
        [0.125, 0.375],
    ]
    # Connect the two layers off-axis. A single-valued roof would cover air.
    branch = [(x + 0.20, y, z) for y in (-0.25, -0.05, 0.15, 0.25)]
    curved = layers([top, bottom, *branch], h, radius_h=1)
    assert curved["components"] == 1 and curved["same_component_return"] > 0
    assert curved["different_components"] == 0 and curved["gap_m3"] > 0
    assert layers([top, top], h) == layers([top], h)


def test_geometry_clips_inside_drum_and_rejects_invalid_extent():
    out = layers([(0, -0.99, 0)], 0.125)
    assert all(-1 <= lo < hi <= 1 for _, lo, hi, _ in out["segments"])
    with pytest.raises(ValueError):
        layers([(0, 1.1, 0)], 0.1)
    with pytest.raises(ValueError):
        layers([(0, 0, 0)], 0.1, radius_h=2)


@pytest.fixture(scope="module")
def reference():
    return sph.simulate(sph.Case(frames=2, across=6))


def test_control_reproduces_source_without_edits(reference):
    before = phase.digest(reference)
    base = phase.experiment(reference)
    other = phase.experiment(reference, phase.FRICTION, 1)
    assert phase.digest(reference) == before
    assert all(f["solid_rms_mm"] == f["liquid_rms_mm"] == 0 for f in base["frames"])
    assert other["frames"][-1]["solid_rms_mm"] > 0
    assert other["max_momentum_error_ns"] < 1e-6 and not other["signed_off"]
    assert not other["calibrated"] and other["simulation_updates"] == []


@pytest.mark.parametrize("mode", ["wall", "layers", "dense", "screen"])
def test_cpu_cli_immutable_and_reverified(mode, reference, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "storage_root", lambda: tmp_path)
    source = tmp_path / "source.json"
    cli.write(source, reference)
    dest = tmp_path / "projects" / "trial.json"
    dest.parent.mkdir()
    args = [mode, str(source), str(dest)]
    cli.main(["run", *args])
    cli.main(["verify", *args])
    with pytest.raises(ValueError, match="覆盖"):
        cli.main(["run", *args])
    dest.write_text("{}")
    with pytest.raises(ValueError, match="不符"):
        cli.main(["verify", *args])


def test_sampling_agreement_requires_same_cell_and_vertical_overlap():
    from frametrace.cg_phase_surface import _persistent

    def stack(index, lo, hi, root=0):
        return {"segments": [[index, -0.8, lo, 0], [index, hi, 0.7, root]]}

    base = stack(49, -0.25, 0)
    fine = stack(194, -0.25, -0.05)
    assert _persistent(base, fine, stack(194, -0.22, 0), 0.125) == [
        [49, 194, -0.22, -0.05]
    ]
    for bad in (
        stack(196, -0.2, 0),
        stack(194, 0.1, 0.4),
        stack(194, -0.25, 0, root=4),
        stack(194, -0.08, 0),
    ):
        assert not _persistent(base, fine, bad, 0.125)
