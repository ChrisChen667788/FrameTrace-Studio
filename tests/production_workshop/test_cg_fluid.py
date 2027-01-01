import json
from copy import deepcopy
from dataclasses import replace
from math import dist, fsum, hypot, inf, pi

import pytest

from frametrace.cg_fluid import (
    HZ,
    RHO,
    ZERO,
    Case,
    G,
    Liquid,
    contact_deltas,
    gradient,
    grid,
    kernel,
    liner_delta,
    simulate,
    solid_step,
    surface,
)
from frametrace.cg_fluid_audit import audit, compare, diagnostics, restart
from frametrace.fusion import moment, world
from frametrace.mill_3d import STIFFNESS, Grain
from tools.cg_fluid import record, replay, write


@pytest.fixture(scope="module")
def compact():
    return simulate(Case(frames=3, across=6))


@pytest.fixture(scope="module")
def film():
    return record(Case(frames=45, across=6))


@pytest.mark.parametrize(
    "override",
    [
        {"drag": float("nan")},
        {"level": inf},
        {"across": True},
        {"fluid_hz": 499},
        {"strain": 0},
        {"dem_hz": 9000},
        {"wall_factor": 12},
        {"contact_factor": -1},
        {"buoyancy": 1},
        {"frames": 1},
        {"seed": -2},
    ],
)
def test_controls(override):
    with pytest.raises(ValueError):
        Case(**override)


def test_partial_fill_and_mass():
    low = Liquid(Case(level=-0.6))
    high = Liquid(Case(level=-0.3))
    assert 0 < len(low.p) < len(high.p)
    assert low.mass == RHO * low.dx**3
    assert len(set(low.p)) == len(low.p)
    for x, y, z in low.p:
        assert (
            hypot(x, y) <= 1 - 0.5 * low.dx
            and abs(z) <= 0.5 - 0.5 * low.dx
            and y <= -0.6
        )


def test_pairs_match_all_pairs():
    fluid = Liquid(Case(across=6))
    for _ in range(2):
        exact = {
            (i, j)
            for i, p in enumerate(fluid.p)
            for j, q in enumerate(fluid.p[:i])
            if dist(p, q) < 2 * fluid.dx
        }
        assert len(fluid.pairs) == len(exact)
        assert {(i, j) for i, j, _, _ in fluid.pairs} == exact
        fluid.advance()


def test_kernel_moments():
    step = 1 / 1000
    assert fsum(
        4 * (i * step) ** 2 * kernel(i * step) * step for i in range(2000)
    ) == pytest.approx(1, abs=1e-11)
    for q in (0.25, 0.99, 1.00, 1.5, 2.1):
        assert gradient(q) == pytest.approx(
            (kernel(q - 1e-6) - kernel(q + 1e-6)) / 2e-6, abs=1e-8
        )
    liquid = Liquid(Case(across=6))
    for p, r in zip(liquid.p, liquid.rho, strict=True):
        assert r == pytest.approx(
            fsum(RHO / pi * kernel(dist(p, q) / liquid.dx) for q in liquid.p)
        )


def test_pressure_has_no_tension_or_net_force():
    f = Liquid(Case())
    f.p = [(-0.02, 0.0, 0.0), (0.02, 0.0, 0.0)]
    f.v = [ZERO, ZERO]
    f.rebuild()
    assert f.forces() == [[0, -G, 0], [0, -G, 0]]
    f.rho = [1.1 * RHO] * 2
    a, b = f.forces()
    assert a[0] == -b[0] < 0


def test_viscous_impulse_opposes_slip():
    f = Liquid(Case(across=6))
    f.p = [(-0.02, 0.0, 0.0), (0.02, 0.0, 0.0)]
    f.v = [(0.0, 0.0, 1.0), (0.0, 0.0, -1.0)]
    f.rebuild()
    a, b = f.forces()
    assert a[2] == -b[2] < 0
    f.v = [(1.0, 0.0, 1.0)] * 2
    assert f.forces() == [[0, -G, 0], [0, -G, 0]]


def test_wall_endcap_and_momentum():
    f = Liquid(Case(across=6))
    p, v = f.bound((2.0, 0.0, 1.0), (1.0, 2.0, 3.0))
    assert p == (1 - 0.5 * f.dx, 0.0, 0.5 - 0.5 * f.dx)
    assert v == (0.0, 2.0, 0.0)
    assert f.bound((-2.0, 0.0, 1.0), (1.0, 2.0, -3.0))[1] == (1.0, 2.0, -3.0)
    f.v = [(0.0, -1.0, 1.0)] * len(f.p)
    before = f.momentum()
    f.advance()
    after = f.momentum()
    assert f.wall[2] < 0
    assert [a - b for a, b in zip(after, before, strict=True)] == pytest.approx(
        [f.wall[0], f.wall[1] - G * f.mass * len(f.p) * f.dt, f.wall[2]], abs=1e-9
    )


def test_dry_particle_falls_in_vacuum():
    c = Case()
    f = Liquid(c)
    g = Grain((0.0, 0.5, 0.0), ZERO, 0.045, 2900.0, 0)
    assert f.couple(g) == ZERO
    ext, _ = solid_step([g], {}, c, 0, [])
    assert g.v[1] == pytest.approx(-G / HZ)
    assert ext[1] == pytest.approx(-G * g.mass / HZ)


def test_buoyancy_responds_to_wetness():
    f = Liquid(Case(drag=0))
    g = Grain((0.0, -0.5, 0.0), ZERO, 0.045, 2900.0, 0)
    kick = f.couple(g)
    assert 0 < kick[1] < g.mass * RHO / g.rho * G * f.dt
    assert f.momentum() == pytest.approx(tuple(-v for v in kick))
    g.p = (0.0, -0.7, 0.0)
    assert f.couple(g)[1] > kick[1]


def test_reciprocal_drag_energy():
    f = Liquid(Case(buoyancy=False))
    g = Grain((0.1, -0.65, -0.12), (0.8, 0.35, -0.68), 0.045, 2900.0, 0)
    follower = Grain(g.p, ZERO, 0.045, 2900.0, 1)
    before = 0.5 * g.mass * hypot(*g.v) ** 2
    impulse = f.couple(g)
    assert all(abs(u) > 1e-6 for u in impulse)
    assert f.momentum() == pytest.approx(tuple(-v for v in impulse))
    after = 0.5 * g.mass * hypot(*g.v) ** 2 + 0.5 * f.mass * fsum(
        hypot(*v) ** 2 for v in f.v
    )
    assert before - after == pytest.approx(f.dissipated, abs=1e-13)
    f.couple(follower)
    assert all(a * b > 0 for a, b in zip(follower.v, g.v, strict=True))


def test_fresh_feedback_contrast(compact):
    disabled = simulate(Case(frames=3, across=6, drag=0, buoyancy=False))
    assert (
        disabled["stats"]["drag_impulse_norms_ns"]
        == disabled["stats"]["buoyancy_impulse_ns"]
        == 0
    )
    assert compact["frames"][0] == disabled["frames"][0]
    comparison = compare(compact, disabled)
    assert comparison["fluid_velocity_rms_m_s"] > 0
    assert comparison["solid_trajectory_rms_m"] > 0
    assert comparison["surface_envelope_rms_m"] > 0
    assert comparison["liquid_mass_change_kg"] == 0


def test_impulse_and_volume_readback(compact):
    assert audit(compact)["max_readback_residual_ns"] < 1e-7
    data = diagnostics(compact)
    assert data["energy_closed"] is False
    assert data["reference_volume_m3"] == pytest.approx(
        compact["stats"]["liquid_mass_kg"] / RHO
    )
    assert (
        data["sample_ranges"]["volume_kernel_m3"][0]
        != data["sample_ranges"]["volume_kernel_m3"][1]
    )
    broken = deepcopy(compact)
    broken["frames"][1]["external_ns"] = [0.0, 0.0, 0.0]
    with pytest.raises(ValueError, match="impulse"):
        audit(broken)


def test_fracture_ledger(film):
    doc, _, _ = film
    metrics = audit(doc)
    assert metrics["remaining"] + metrics["broken"] == 72
    assert metrics["broken"] > 0 and metrics["fragments"] > 12
    assert metrics["released_j"] > 0
    broken = deepcopy(doc)
    broken["events"][0]["released_j"] *= 0.9
    with pytest.raises(ValueError, match="energy"):
        audit(broken)
    broken = deepcopy(doc)
    broken["frames"][-1]["bonds"].append(doc["events"][0]["pair"])
    with pytest.raises(ValueError, match="Topology"):
        audit(broken)


def test_surface_is_a_one_way_view(compact):
    f = Liquid(Case(across=6))
    before = f.state()
    mesh = surface(f)
    x, z, bed = grid()
    assert f.state() == before
    assert len(z) == len(mesh) == 24 and len(x) == 48
    assert all(
        len(strip) == 48 and strip[0] == bed[0] and strip[-1] == bed[-1]
        for strip in mesh
    )
    assert mesh == compact["frames"][0]["y"]
    assert mesh != compact["frames"][-1]["y"]
    assert all(
        floor <= h <= -floor for row in mesh for floor, h in zip(bed, row, strict=True)
    )


def test_tripwires():
    fluid = Liquid(Case())
    fluid.v[0] = (80.0, 0.0, 0.0)
    with pytest.raises(ArithmeticError, match="CFL"):
        fluid.advance()
    fluid = Liquid(Case())
    fluid.p[1] = fluid.p[0]
    with pytest.raises(ArithmeticError, match="Coincident"):
        fluid.rebuild()
    fluid.p = [(0.0, 0.0001 * i, 0.0) for i in range(6)]
    with pytest.raises(ArithmeticError, match="compression"):
        fluid.rebuild()


def test_restart_after_break(film):
    doc, _, _ = film
    i = int(doc["events"][0]["t"] * 24)
    assert restart(doc, i) == i + 1
    assert restart(doc, 30) == 31
    altered = deepcopy(doc)
    altered["frames"][31]["fluid"][0][3] += 0.02
    with pytest.raises(ValueError, match="restart"):
        restart(altered, 30)


def test_penalty_preserves_bonds():
    g = Grain((0.96, 0.0, 0.0), ZERO, 0.045, 2900.0, 0)
    c = Case(omega=0.0, wall_factor=4)
    assert liner_delta(g, c)[0] == pytest.approx(-3 * STIFFNESS * 0.005)
    h = Grain((0.874, 0.0, 0.0), ZERO, 0.045, 2900.0, 1)
    assert not list(contact_deltas([g, h], {(0, 1): 0.09}, 6))
    (_, a, _), (_, b, _) = list(contact_deltas([g, h], {}, 6))
    assert a[0] == pytest.approx(5 * STIFFNESS * 0.004)
    assert b[0] == -a[0]


def test_refinement_contrast(compact):
    c = Case(frames=3, across=6)
    for name, value in (("dem_hz", 2 * HZ), ("fluid_hz", 960), ("across", 7)):
        refined = simulate(replace(c, **{name: value}))
        result = compare(compact, refined)
        assert result["vary"] == [name]
        assert (result["fluid_velocity_rms_m_s"] is None) == (name == "across")
    with pytest.raises(ValueError, match="Confounded"):
        compare(compact, simulate(replace(c, strain=0.15, drag=0)))


def test_replay_covers_original_intervals(film):
    doc, dense, peaks = film
    assert peaks[-1][2] > 0
    assert set(dense) == {moment(i)[2] for i in range(481, 1201)}
    rows = replay(doc, dense)
    assert len(rows) == 720
    for i, item in enumerate(rows, 481):
        assert item["frame"] == i
        assert len(item["particles"]) == 54
        assert item["particles"][0][:3] == list(world(*dense[moment(i)[2]][0]))
        assert len(item["water"]) == (1152 if i >= 961 else 0)
        assert len(item["flow"]) == (32 if i >= 961 else 0)
        assert all(hypot(*v[3:]) <= 0.47 + 1e-12 for v in item["flow"])


def test_exclusive_output_and_invalid_data(tmp_path, compact):
    p = tmp_path / "study.json"
    write(p, compact)
    assert audit(json.loads(p.read_bytes())) == audit(compact)
    with pytest.raises(FileExistsError):
        write(p, {"untrusted": "replacement"})
    bad = tmp_path / "bad.json"
    with pytest.raises(ValueError):
        write(bad, {"invalid": inf})
    assert not bad.exists()


def test_reject_mixed_or_missing_dense(film):
    doc, dense, _ = film
    with pytest.raises(ValueError, match="ticks"):
        replay(doc, {k: p for k, p in dense.items() if k})
    with pytest.raises(ValueError, match="Mixed DEM"):
        replay(doc, {**dense, 0: dense[10]})
    with pytest.raises(ValueError, match="Invalid DEM"):
        replay(doc, {**dense, 0: [(inf, 0.0, 0.0)] * 54})


def test_stiff_contact_ticks_restore_and_reciprocity():
    case = Case(frames=2, dem_hz=4 * HZ, wall_factor=6, contact_factor=6, across=6)
    a = Grain((0.0, 0.0, 0.0), ZERO, 0.045, 2900.0, 0)
    b = Grain((0.086, 0.0, 0.0), ZERO, 0.045, 2900.0, 1)
    change, overlap = solid_step([a, b], {}, case, 0, [])
    assert change[0] == 0
    assert a.v[0] == pytest.approx(-b.v[0])
    assert b.v[0] == pytest.approx(6 * STIFFNESS * overlap / b.mass / case.dem_hz)
    doc, dense, _ = record(case)
    assert restart(doc, 0) == 1
    assert max(dense) <= 160
    assert dense[0] == [
        tuple(g[k] for k in "xyz") for g in doc["frames"][0]["particles"]
    ]


def test_cli_and_python_stiffness_have_same_serialization():
    c = Case(frames=2, across=6, wall_factor=6, contact_factor=6)
    floating = replace(c, wall_factor=6.0, contact_factor=6.0)
    assert json.dumps(simulate(c)) == json.dumps(simulate(floating))
