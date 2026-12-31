import json
from hashlib import sha256
from math import dist, fsum, sqrt

import pytest

from frametrace.mill_3d import (
    FLUID_HZ,
    RHO,
    ZERO,
    Carrier,
    Grain,
    _charge,
    _dem,
    _equilibrium,
    _macro,
    simulate,
)
from tools.mill_3d import export


def _fluid_momentum(fluid):
    return tuple(
        fsum(row[j] * row[6] * fluid.dx**3 for row in fluid.sample()) for j in (3, 4, 5)
    )


def test_fluid_at_rest_and_stencil_clipped_on_two_walls():
    medium = Carrier(8)
    initial = medium.sample()
    for _ in range(5):
        medium.step()
    for first, last in zip(initial, medium.sample(), strict=True):
        assert first == pytest.approx(last, abs=1e-11)
    wall = medium.stencil((0.955, 0, 0.455))
    assert sum(w for _, w in wall) == pytest.approx(1)
    assert 1 <= len(wall) < 8


def test_grain_pushes_fluid_and_fluid_pushes_second_grain_in_all_axes():
    medium = Carrier(8)
    p = (0.051, 0.068, 0.05)
    incident = (1, -0.5, 0.4)
    moving = Grain(p, incident, 0.045, 2900, 1)
    still = Grain(p, ZERO, 0.045, 2900, 2)
    medium.couple(moving, 3)
    assert 0 < dist(moving.v, ZERO) < dist(incident, ZERO)
    medium.couple(still, 3)
    assert all(i * j > 0 for i, j in zip(still.v, incident))
    before = tuple(
        (v - a - b) * moving.mass for v, a, b in zip(incident, moving.v, still.v)
    )
    # Moment recovery sums nearly cancelling populations over 208 cells in SI.
    # Use an absolute budget that also applies after wall reflection.
    assert _fluid_momentum(medium) == pytest.approx(before, abs=1e-10)
    for _ in range(4):
        medium.step()
    after = tuple(p - w for p, w in zip(_fluid_momentum(medium), medium.wall))
    assert after == pytest.approx(before, abs=1e-10)


def test_disabled_drag_is_an_independent_zero_flow_control():
    coupled = simulate(frames=2, cells=8)
    dry_control = simulate(frames=2, cells=8, drag=0)
    first = coupled["frames"][-1]
    control = dry_control["frames"][-1]
    assert coupled["stats"]["peak_mach"] > 0
    assert dry_control["stats"]["peak_mach"] < 1e-12
    assert first["particles"][0]["vz"] != control["particles"][0]["vz"]
    assert any(abs(row[5]) > 1e-7 for row in first["fluid"])


def test_breakage_requires_strain_and_preserves_particles():
    grains, links = _charge(17)
    delta = 1 / (FLUID_HZ * 20)
    events = []
    _dem(grains, links, 0.006, 2.25, delta, 0.0, events)
    assert not events
    a, b = grains[:2]
    a.p = tuple(x + (x - y) * 0.02 for x, y in zip(a.p, b.p))
    _dem(grains, links, 0.006, 2.25, delta, delta, events)
    assert (0, 1) not in links
    assert events[0]["pair"] == [0, 1] and events[0]["released_j"] > 0
    assert len(grains) == 54


def test_collision_and_rupture_over_several_frames():
    demo = simulate(frames=13, cells=8, strain=0.006)
    assert demo["calibrated"] is False
    assert demo["stats"]["max_balance_error_kg_m_s"] < 1e-7
    assert demo["stats"]["max_fluid_mass_relative_error"] < 1e-10
    assert demo["stats"]["broken"] > 0
    links = set(map(tuple, demo["frames"][0]["bonds"]))
    for n, frame in enumerate(demo["frames"]):
        assert frame["t"] == n / 24
        assert (
            fsum(g["mass"] for g in frame["particles"])
            == demo["stats"]["solid_mass_kg"]
        )
        live = set(map(tuple, frame["bonds"]))
        assert live <= links
        links = live
    assert len(links) + len(demo["events"]) == demo["stats"]["bonds_initial"]
    assert len({tuple(row["pair"]) for row in demo["events"]}) == len(demo["events"])


@pytest.mark.parametrize(
    "change",
    [
        {"frames": True},
        {"frames": 289},
        {"cells": 9},
        {"substeps": 8},
        {"seed": 1.5},
        {"drag": float("nan")},
        {"omega": float("inf")},
        {"strain": -1.0},
    ],
)
def test_invalid_input_rejected(change):
    with pytest.raises(ValueError):
        simulate(**change)


def test_fail_closed_on_unstable_medium_and_particle_escape():
    with pytest.raises(ArithmeticError, match="马赫数"):
        _macro(_equilibrium(1.0, (0, 0, 0.16 / sqrt(3))))
    with pytest.raises(ArithmeticError, match="密度"):
        _macro(_equilibrium(1.2, ZERO))
    with pytest.raises(ArithmeticError, match="超出流体网格"):
        Carrier(8).stencil((2, 0, 0))
    a = Grain(ZERO, (0, 0, 40), 0.045, 2900, 1)
    with pytest.raises(ArithmeticError, match="位移"):
        _dem([a], {}, 0.01, 2.25, 0.001, 0.0, [])


def test_repeatable_export_does_not_overwrite(tmp_path):
    path = tmp_path / "cache.json"
    result = export(path, frames=2, cells=8)
    assert sha256(path.read_bytes()).hexdigest() == result["sha256"]
    assert json.loads(path.read_text()) == simulate(frames=2, cells=8)
    assert all(
        abs(row[6] - RHO) < 1e-9
        for row in json.loads(path.read_text())["frames"][0]["fluid"]
    )
    with pytest.raises(FileExistsError):
        export(path)
