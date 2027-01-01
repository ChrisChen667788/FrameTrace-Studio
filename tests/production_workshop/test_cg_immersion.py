"""Physical analytic controls, never field acceptance."""

import math

import pytest

from frametrace.cg_fluid import RHO, G
from frametrace.cg_immersion import cap, compare, integrate, wet_fraction
from tools.cg_immersion import benchmark


@pytest.mark.parametrize("n", [(1, 0, 0), (0, -1, 0), (1, -2, 3), (5, 7, -11)])
@pytest.mark.parametrize("d", [-2, -1, -0.97, -0.375, 0, 0.25, 0.98, 1, 2])
def test_inclined_cap(n, d):
    r = 0.125
    ref = cap(r, r * d, n)
    u = integrate(r, r * d, n)
    h = 1 + min(1, max(-1, d))
    assert ref["fraction"] == pytest.approx(h * h * (3 - h) / 4)
    assert u["force_n"] == pytest.approx(ref["force_n"], abs=1e-12)
    assert u["reaction_n"] == [-x for x in u["force_n"]]
    assert sum(p["area_m2"] for p in u["patches"]) == pytest.approx(ref["wet_area_m2"])
    normal = [x / math.hypot(*n) for x in n]
    for p in u["patches"]:
        depth = r * d - math.fsum(
            x * q for x, q in zip(p["offset_m"], normal, strict=True)
        )
        assert p["pressure_pa"] == pytest.approx(depth * G * RHO)
        assert math.hypot(*p["offset_m"]) == pytest.approx(r)
        assert sum(a * b for a, b in zip(p["force_n"], p["offset_m"], strict=True)) < 0


def test_nonuniform_pressure_has_lateral_resultant():
    # p = P0 + kx on the lower hemisphere. ∫ n_x² dA = 2πR²/3.
    r, p0, k = 0.1, 2000, 600
    result = integrate(r, 0, (0, 0, 1), pressure=lambda x, d: p0 + k * x[0])
    assert not result["hydrostatic"]
    assert result["force_n"] == pytest.approx(
        [-2 * math.pi * r**3 * k / 3, 0, p0 * math.pi * r * r], abs=1e-12
    )
    whole = integrate(r, 2 * r, pressure=lambda x, d: p0)
    assert math.hypot(*whole["force_n"]) < 1e-11
    assert integrate(r, -r, pressure=lambda x, d: 1 / 0)["patches"] == []


def test_submerged_force_invariant_to_deep_uniform_pressure():
    for depth in (1, 10000):
        result = integrate(0.0001, depth, (1, 2, 3))
        assert math.hypot(*result["force_n"]) == pytest.approx(
            RHO * G * 4 * math.pi * 0.0001**3 / 3, rel=1e-12
        )


@pytest.mark.parametrize("shells", [1, 2])
def test_discrete_complement_and_symmetry(shells):
    for n in ((1, 0, 0), (1, 1, 1), (1, -2, 3)):
        assert wet_fraction(shells, 0, n) == pytest.approx(0.5)
        for depth in (0.03, 0.09, 0.12, 0.26, 0.88):
            assert wet_fraction(shells, depth, n) + wet_fraction(
                shells, -depth, n
            ) == pytest.approx(1)
    assert wet_fraction(shells, 0.05, (1, 0, 0)) != wet_fraction(
        shells, 0.05, (1, 1, 1)
    )
    assert compare(0.1, 0.005, (1, 0, 0))["surface_error"] < 1e-12


def test_invalid_quantities():
    for invalid in (0, -1, True, math.inf, math.nan):
        with pytest.raises(ValueError):
            integrate(invalid, 0)
    for p in (-1, math.nan, True, math.inf):
        with pytest.raises(ValueError):
            integrate(1, 0, pressure=lambda x, d, p=p: p)
    with pytest.raises(ValueError):
        cap(1, 0, (0, 0, 0))
    with pytest.raises(ValueError):
        wet_fraction(3, 0, (0, 1, 0))


def test_fixed_grid_not_monotone_in_angular_error():
    b = benchmark()
    assert b["case_count"] == 1608 and not b["signed_off"]
    assert b["metrics"]["surface"]["peak"] < 1e-12
    assert b["metrics"]["14"]["mae"] > b["metrics"]["28"]["mae"] > 0
    assert b["worse_28"] > 0
