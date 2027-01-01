"""Neighbour order, sampling bias, stability bounds, and the offline probe CLI."""

from math import dist, pi

import pytest

from frametrace import cg_fluid as sph
from frametrace.cg_fluid_audit import audit
from frametrace.cg_fluid_probe import velocity
from tools import cg_refine as cli


@pytest.mark.parametrize("n", [6, 8, 10, 12])
def test_optimized_bins_preserve_pair_and_sum_order(n):
    fluid = sph.Liquid(sph.Case(across=n, fluid_hz=960))
    fluid.advance()
    bins, pairs = {}, []
    scale = fluid.mass / (pi * fluid.dx**3)
    rho = [scale] * len(fluid.p)
    width = 2 * fluid.dx
    for i, p in enumerate(fluid.p):
        for j in sph.near(bins, p, width):
            d = dist(p, fluid.p[j])
            if d < width:
                q = d / fluid.dx
                delta = scale * sph.kernel(q)
                rho[i] += delta
                rho[j] += delta
                pairs.append((i, j, d, sph.gradient(q) / (pi * fluid.dx**4)))
        bins.setdefault(sph.key(p, width), []).append(i)
    assert fluid.pairs == pairs and fluid.rho == rho and fluid.bins == bins


def test_partial_support_reproduces_translation_without_mutating_solver():
    fluid = sph.Liquid(sph.Case())
    fluid.v = [(0.4, 1.6, -0.9)] * len(fluid.p)
    fluid.v[0] = (90, 2, 5)
    state = fluid.state()
    measured = velocity(fluid, fluid.p[0], omit=0)
    assert measured["normalized_mps"] == pytest.approx(fluid.v[1])
    assert measured["raw_mps"] != pytest.approx(fluid.v[1])
    assert velocity(fluid, (0, 0.95, 0)) is None
    with pytest.raises(ValueError):
        velocity(fluid, (0, float("nan"), 0))
    assert state == fluid.state()


@pytest.fixture(scope="module")
def case():
    return sph.simulate(sph.Case(frames=3, across=6))


@pytest.mark.parametrize(
    "field,bad",
    [
        ("max_cfl", 0.001),
        ("max_cfl", sph.CFL_LIMIT),
        ("max_density_ratio", 0.5),
        ("max_density_ratio", 1.5501),
        ("max_density_ratio", True),
        ("max_density_ratio", float("nan")),
    ],
)
def test_omitted_substeps_still_bound_extrema(case, field, bad):
    doc = case | {"stats": case["stats"] | {field: bad}}
    with pytest.raises(ValueError, match="stability"):
        audit(doc)


@pytest.mark.parametrize("across", [6, 8, 12])
def test_speed_tripwire_two_sides(across):
    # Uniform free translation in the absence of internal forces. Choose dx
    # and dt exactly as in the solver so the CFL bound is not a tunable fudge.
    for fraction in (0.999, 1.001):
        liq = sph.Liquid(sph.Case(across=across, fluid_hz=960))
        size = len(liq.p)
        liq.forces = lambda count=size: [sph.ZERO] * count
        liq.v = [(sph.CFL_LIMIT * fraction * liq.dx / liq.dt - sph.SOUND, 0, 0)] * len(
            liq.p
        )
        if fraction > 1:
            with pytest.raises(ArithmeticError, match="CFL"):
                liq.advance()
        else:
            liq.advance()
            assert liq.peak_cfl == pytest.approx(sph.CFL_LIMIT * fraction)


def test_probe_commands(case, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "storage_root", lambda: tmp_path)
    dest = tmp_path / "projects" / "probe.json"
    dest.parent.mkdir()
    raw = tmp_path / "input.json"
    cli.write(raw, case)
    args = [str(dest), "--source", str(raw)]
    cli.main(["probe", *args])
    cli.main(["probe-verify", *args])
    doc = cli.read(dest)
    count = sum(v["total"] for v in doc["leave_one_velocity_out"].values())
    assert count == case["stats"]["fluid_samples"] * 3
    assert not doc["calibrated"] and not doc["simulation_updates"]
    with pytest.raises(FileExistsError):
        cli.main(["probe", *args])
    dest.write_text("{}")
    with pytest.raises(ValueError, match="不匹配"):
        cli.main(["probe-verify", *args])


def test_proximity_can_flag_pair_without_overriding_cfl(monkeypatch, case):
    from frametrace import cg_fluid_probe as probe

    real = probe.restore

    def inject(config, row):
        grains, bonds, liq = real(config, row)
        if row["t"]:
            i, j, _d, w = liq.pairs[0]
            liq.pairs[0] = i, j, 0.05 * liq.dx, w
        return grains, bonds, liq

    monkeypatch.setattr(probe, "restore", inject)
    report = probe.report(case)
    assert report["proximity_review_s"] == [1 / 24, 2 / 24]
    assert report["samples"][1]["nearest_in_support_h"] == pytest.approx(0.05)
    assert report["substep_cfl_margin"] > 0
