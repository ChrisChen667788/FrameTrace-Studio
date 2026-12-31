import math

import pytest

from frametrace.mill_charge import (
    BED,
    LINER_RADIUS,
    SLOPE,
    SLURRY_RADIUS,
    G,
    Path,
    charge,
    intercept,
    surface_level,
)


def test_mixed_charge_repeatable_and_contained():
    a = charge()
    assert a == charge()
    assert {d for _, _, _, d, _ in a} == {0.05, 0.06, 0.08}
    assert {k for *_, k in a} == {"media", "ore0", "ore1", "ore2", "ore3"}
    paths = set()
    for x, path, _, diameter, _ in a:
        # x includes at most 31 mm of bounded axial flutter.
        assert abs(x) + 0.031 + diameter / 2 < 2.93
        paths.add((path, diameter))
    assert len(paths) > 50
    for path, d in paths:
        for i in range(800):
            sample = path.yz(i * path.period / 800)
            assert math.hypot(*sample) + d / 2 < LINER_RADIUS


def test_release_follows_gravity_and_joins_return_continuously():
    for p in {path for _, path, *_ in charge()}:
        for t in (0, p.lift, p.lift + p.flight, p.period):
            assert math.dist(p.yz(t - 1e-7), p.yz(t + 1e-7)) < 1e-5
        assert p.period > 0 and p.flight > 0.05 and p.roll > 0
        y, z = p.yz(p.lift + p.flight)
        assert z == pytest.approx(p.level + SLOPE * y)
        dt = 1 / 240
        t = p.lift + p.flight / 2
        a, b, c = (p.yz(t + delta) for delta in (-dt, 0, dt))
        assert (a[1] - 2 * b[1] + c[1]) / dt**2 == pytest.approx(-G)
        assert (c[0] - a[0]) / (2 * dt) == pytest.approx(-p.inward)
        phi = math.atan2(*reversed(p.yz(0.1)))
        assert phi - p.theta == pytest.approx(math.tau * 3.5 / 60 * 0.1)


def test_wet_surface_tapers_at_liner():
    start, end = intercept(SLURRY_RADIUS, BED - 0.023)
    assert start < 0 < end
    assert len({surface_level(0.4, 0.8, i / 24) for i in range(96)}) == 96
    for y in (start, end):
        for t in (0, 1, 2, 3, 4):
            assert math.hypot(y, surface_level(1, y, t)) == pytest.approx(SLURRY_RADIUS)
    for i in range(201):
        y = start + (end - start) * i / 200
        for j in range(15):
            assert math.hypot(y, surface_level(0.4, y, j / 4)) <= SLURRY_RADIUS + 1e-7


@pytest.mark.parametrize("rpm", [0, -1, 19, float("nan"), float("inf")])
def test_unsupported_time_scale_fails(rpm):
    with pytest.raises(ValueError):
        charge(rpm)


def test_wrong_radius_rejected():
    with pytest.raises(ValueError):
        Path.make(2.05, 0.36, -0.7, 0.16, 1.2)
