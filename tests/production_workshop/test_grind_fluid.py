import json
from math import acos, exp, fsum, sqrt

import pytest

from frametrace.grind_fluid import _transport, solve


def disk(x=0.0, y=-0.6, vx=0.0, vy=0.0):
    return {"id": 1, "x": x, "y": y, "r": 0.1, "vx": vx, "vy": vy}


def test_resting_lake_with_dry_shore_and_airborne_motion():
    stationary = solve({"frames": [[disk(), {**disk(y=0.3, vx=2), "id": 2}]] * 12})
    for frame in stationary["frames"]:
        assert frame["surface"] == pytest.approx(
            [max(-0.39, z) for z in stationary["bed"]]
        )
        assert frame["velocity"] == pytest.approx([0.0] * 128, abs=1e-12)
        assert frame["area_m2"] == pytest.approx(
            acos(0.39) - 0.39 * sqrt(1 - 0.39**2), abs=1e-4
        )
    assert stationary["stats"]["max_relative_mass_error"] < 1e-12


def test_small_pulse_propagates_at_gravity_wave_speed():
    # A weak Gaussian on a flat 0.4 m bed splits into two waves at sqrt(g*h).
    dx, depth, n = 0.005, 0.4, 401
    c = sqrt(9.81 * depth)
    dt = 0.35 * dx / c
    x = [(i - n // 2) * dx for i in range(n)]
    h = [depth + 1e-5 * exp(-((xi / 0.05) ** 2)) for xi in x]
    u = [0.0] * n
    for _ in range(120):
        h, q = _transport(h, u, [0.0] * n, dt / dx)
        u = [v / d for v, d in zip(q, h)]
    peak = max(range(n // 2, n), key=h.__getitem__)
    assert abs(x[peak] - c * dt * 120) < 2 * dx
    assert h == pytest.approx(h[::-1], abs=1e-12)


def test_entry_displaces_outward_not_a_uniform_horizontal_push():
    entry = solve({"frames": [[disk(y=-0.32, vy=-2)], [disk(y=-0.40, vy=-2)]]})
    frame = entry["frames"][1]
    assert frame["surface"][64] < -0.39
    assert frame["velocity"][60] < 0 < frame["velocity"][67]
    assert frame["momentum_per_m"] == pytest.approx(0, abs=1e-10)


def test_forced_slosh_wet_dry_conservation_and_dissipation():
    rows = [[disk(x=-0.5 + j / 24, vx=1)] for j in range(24)] + [[]] * 48
    result = solve({"frames": rows, "fps": 24})
    assert len(result["frames"]) == len(rows)
    assert result["stats"]["steps"] > len(rows)
    assert 0 < result["stats"]["max_courant"] < 0.4
    assert result["stats"]["max_relative_mass_error"] < 1e-12
    assert result["stats"]["max_surface_excursion_m"] > 0.005
    assert result["frames"][1]["momentum_per_m"] > 0
    energy = [f["energy_per_m"] for f in result["frames"]]
    assert energy[24] > energy[-1] > energy[0]
    wet_counts = set()
    for frame in result["frames"]:
        depths = [y - z for y, z in zip(frame["surface"], result["bed"])]
        assert min(depths) >= 0
        wet_counts.add(sum(d > 1e-5 for d in depths))
        assert fsum(depths) * 2 / len(depths) == pytest.approx(
            result["frames"][0]["area_m2"], abs=1e-12
        )
    assert len(wet_counts) > 1
    assert json.loads(json.dumps(result, allow_nan=False)) == result


def test_particle_reordering_and_fracture_do_not_bridge_unrelated_ids():
    other = {**disk(x=0.4), "id": 7}
    a, b = disk(x=-0.3, vx=1), disk(x=-0.26, vx=1)
    children = [{**disk(x=0.1 * i), "id": 20 + i, "r": 0.07} for i in (1, 2)]
    result = solve({"frames": [[a, other], [b, other], children, children]})
    reordered = solve({"frames": [[a, other], [other, b], children, children]})
    assert result == reordered


@pytest.mark.parametrize(
    "kwargs",
    [
        {"cells": 0},
        {"cells": True},
        {"level": 0.3},
        {"level": float("nan")},
        {"fps": 30},
    ],
)
def test_invalid_grid_or_timing(kwargs):
    with pytest.raises(ValueError):
        solve({"frames": [[]], "fps": 24}, **kwargs)


@pytest.mark.parametrize(
    "row", [[disk(vy=float("nan"))], [disk(x=1)], [disk(), disk()], [{}]]
)
def test_bad_particle_cache(row):
    with pytest.raises(ValueError):
        solve({"frames": [[], row]})


def test_reject_wrong_drum_and_empty_timeline():
    with pytest.raises(ValueError):
        solve({"frames": [[]], "radius": 2})
    with pytest.raises(ValueError):
        solve({"frames": []})
