"""951–1000: independent operator or end-to-end checks, never field sign-off."""

from copy import deepcopy
from math import fsum, pi
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from frametrace import cg_coupling_stage as s
from frametrace import cg_coupling_stage_events as e
from frametrace import cg_coupling_stage_meter as meter
from frametrace import cg_coupling_stage_solver as w
from frametrace import cg_fluid as sph
from frametrace.cg_dynamics_next_motion import ZERO, add, cross, dot, mul
from frametrace.mill_3d import STIFFNESS
from tools import cg_coupling_stage as cli

X = (1.0, 0.0, 0.0)
Y = (0.0, 1.0, 0.0)
Z = (0.0, 0.0, 1.0)
K = ((2.0, 0.0, 0.0), (0.0, 3.0, 0.0), (0.0, 0.0, 4.0))


def body():
    g = SimpleNamespace(v=ZERO, p=(1.0, 1.0, 0.0), mass=2.0)
    water = SimpleNamespace(
        p=[ZERO, X], v=[ZERO, ZERO], spin=[ZERO, ZERO], mass=1.0, inertia=0.5
    )
    return g, water


def test_v951_tensor_solve():
    a = ((3, 1, 0), (1, 4, 1), (0, 1, 3))
    assert w.solve(a, (5, 12, 11)) == pytest.approx((1, 2, 3))
    with pytest.raises(ValueError):
        w.solve(((1, 2, 0), (2, 1, 0), (0, 0, 1)), X)


def test_v952_directional_mass():
    g, f = body()
    _, _, k = w.stencil(g, f, [(0, 1.0)])
    assert k[0][1] == k[1][0] == -2.0
    assert w.matvec(k, g.p) == pytest.approx(mul(1.5, g.p))
    assert w.matvec(k, Z) == pytest.approx(mul(5.5, Z))


def test_v953_comoving_stencil():
    g, f = body()
    f.spin = [Z, Z]
    f.v = [ZERO, Y]
    g.v = cross(Z, g.p)
    assert w.stencil(g, f, [(0, 0.7), (1, 0.3)])[1] == pytest.approx(ZERO)


def test_v954_torque_return():
    g, f = body()
    arms, _, _ = w.stencil(g, f, [(0, 0.25), (1, 0.75)])
    w.scatter(f, g, arms, (1, -2, 3))
    total = mul(g.mass, cross(g.p, g.v))
    for i in range(2):
        total = add(add(total, cross(f.p[i], f.v[i]), f.mass), f.spin[i], f.inertia)
    assert total == pytest.approx(ZERO)
    assert add(add(*f.v), g.v, g.mass) == pytest.approx(ZERO)


def test_v955_point_response():
    g, f = body()
    weights = [(0, 0.2), (1, 0.8)]
    arms, u, k = w.stencil(g, f, weights)
    force = (2, 4, -3)
    w.scatter(f, g, arms, force)
    assert w.stencil(g, f, weights)[1] == pytest.approx(add(u, w.matvec(k, force), -1))


def test_v956_stiff_drag():
    j, heat, _ = w.drag_step(K, Y, 1e7, 0)
    assert j[1] == pytest.approx(1 / 3)
    assert 0 < 1 - 3 * j[1] < 1e-6 and heat == pytest.approx(1 / 6)
    with pytest.raises(ValueError):
        w.drag_step(K, Y, -1, 0)


def test_v957_sequential_lift_work():
    j, heat, work = w.drag_step(K, Y, 1, 0.2)
    total = j[1] + 0.2
    assert work == pytest.approx(0.2 * (0.3 - 0.25))
    assert work - heat == pytest.approx(-total + 1.5 * total * total)


def test_v958_no_liquid_support():
    f = w.Reciprocal(sph.Case(across=6), 0.08, 1)
    g = sph._charge(17)[0][0]
    g.p = (0, 0.6, 0)
    old = g.v
    assert f.couple(g) == ZERO and g.v == old and f.dissipated == 0
    with pytest.raises(ValueError):
        w.Reciprocal(f.case, 0.08, 0)


def test_v959_volume_reaction():
    f = w.Reciprocal(sph.Case(across=6), 0.08, 1)
    g = sph._charge(17)[0][0]
    g.p = (0.15, -0.57, 0.02)
    j = f.couple(g)
    assert f.lift > 0 and f.lift == pytest.approx(sph.RHO * sph.G * f.volume_seconds)
    assert add(f.momentum(), j) == pytest.approx(ZERO)
    assert f.angular() + cross(g.p, j)[2] == pytest.approx(0, abs=1e-11)
    assert f.energy() + f.work["solid_exchange_j"] + f.dissipated == pytest.approx(
        f.work["buoyancy_j"]
    )


def test_v960_under_rigid_rotation():
    _, f = body()
    f.spin = [Z, Z]
    f.v = [ZERO, Y]
    assert w.shear(f, 0, 1, 1.0, 5) == 0 and f.v == [ZERO, Y] and f.spin == [Z, Z]


def test_v961_midpoint_dissipation():
    _, f = body()
    f.v[0] = Y
    heat = w.shear(f, 0, 1, 1.0, 3)
    final = 0.5 * fsum(
        dot(v, v) + f.inertia * dot(s, s) for v, s in zip(f.v, f.spin, strict=True)
    )
    assert heat > 0 and 0.5 - final == pytest.approx(heat)
    assert f.v[1][1] + f.inertia * sum(i[2] for i in f.spin) == pytest.approx(0)


def test_v962_longitudinal_shear():
    _, f = body()
    f.v[0] = X
    w.shear(f, 0, 1, 1.0, 2)
    assert f.v[0] == pytest.approx(mul(0.6, X)) and f.spin == [ZERO, ZERO]


def test_v963_compressive_storage():
    f = SimpleNamespace(mass=2.0, rho=[0.5 * sph.RHO, sph.RHO])
    assert w.compression(f) == 0
    r = 1.1 * sph.RHO

    def energy(delta):
        f.rho = [r + delta]
        return w.compression(f)

    assert (energy(0.01) - energy(-0.01)) / 0.02 == pytest.approx(
        2 * sph.SOUND**2 * (r - sph.RHO) / r**2
    )


def test_v964_central_pressure():
    f = w.Reciprocal(sph.Case(across=6), 0.08, 1)
    f.rho[0] *= 3.0
    f.rho[0] = max(f.rho[0], 1.1 * sph.RHO)
    a = [add(x, Y, sph.G) for x in f.pool_forces()]
    assert max(map(w.norm, a)) > 0
    assert sph._sum(a) == pytest.approx(ZERO, abs=1e-10)
    assert sph._sum(cross(x, y) for x, y in zip(f.p, a, strict=True)) == pytest.approx(
        ZERO, abs=1e-10
    )


def test_v965_split_gravity():
    f = w.Centered(sph.Case(across=6), 0.08, 1)
    f.p = [(-0.1, 0, 0), (0.1, 0, 0)]
    f.v = f.spin = [ZERO, ZERO]
    f.v = f.v.copy()
    f.rebuild()
    f.advance()
    assert f.p[0][1] == pytest.approx(-0.5 * sph.G * f.dt**2)
    assert f.v[1][1] == pytest.approx(-sph.G * f.dt)
    assert abs(f.moments[0]["residual_j"]) < 1e-12


def test_v966_discrete_spring():
    a, b = w.spring(0.1, 1, 1200)
    assert a == pytest.approx(
        (w.spring(0.099, 1, 1200)[1] - w.spring(0.101, 1, 1200)[1]) / 0.002
    )
    assert b > 0 and w.spring(0.33, 1, 1200) == (0, 0)


def test_v967_cap_support():
    assert w.supported((0, 0, -0.4), X, (1, 1, -3), 0.1) == mul(3, Z)
    assert w.supported((0, 0, -0.4), Z, (1, 1, -3), 0.1) == ZERO


def test_v968_cylinder_support():
    assert w.supported((0.54, 0.72, 0), (-0.8, 0.6, 0), Y, 0.1) == pytest.approx(
        (-0.48, -0.64, 0)
    )
    assert w.supported((0.9, 0, 0), Y, mul(-1, X), 0.1) == ZERO


def test_v969_rim_support():
    assert w.supported((0.9, 0, 0.4), Y, (2.0, 3.0, 4.0), 0.1) == (-2.0, 0.0, -4.0)
    assert w.supported((0.89, 0, 0.39), Y, (2.0, 3.0, 4.0), 0.1) == ZERO


def test_v970_support_work():
    f = w.Constrained(sph.Case(across=6), 0.08, 1)
    f.p = [(0, -1 + f.dx / 2, 0), (0.1, -0.7, 0)]
    f.v = [ZERO, ZERO]
    f.spin = [ZERO, ZERO]
    f.rebuild()
    f.advance()
    assert f.work["load_support_ns"] == pytest.approx(f.mass * sph.G * f.dt)
    assert f.wall[1] == pytest.approx(f.mass * sph.G * f.dt)
    assert abs(f.work["load_support_j"]) < 1e-12


def test_v971_contact_filter():
    assert w.crowding([(5, 1, 0.009, 0), (2, 3, 0.011, 0)], 0.1) == [(1, 5)]


def test_v972_components():
    assert e.groups(range(6), [(0, 4), (1, 3), (4, 3)]) == [[0, 1, 3, 4], [2], [5]]
    with pytest.raises(ValueError):
        e.groups([0], [(0, 1)])


def test_v973_proximity_recurrence():
    a = {"pairs": [(1, 2)]}
    b = {"pairs": [(1, 2), (2, 3)]}
    r = e.persistence([a, b, {"pairs": []}, a], 20)
    assert r["longest_sampled_s"] == 0.1 and len(r["episodes"]) == 3
    assert r["max_component"] == 3 and r["sampled_pair_s"] == 0.2


def event(pair=(0, 1), tick=1, strain=0.01):
    return {
        "t": tick / 3840,
        "pair": list(pair),
        "elongation": strain,
        "released_j": 0.5 * STIFFNESS * (0.09 * strain) ** 2,
    }


def breaks(*events):
    return e.fracture(*sph._charge(17), list(events), sph.Case(), 0, 1)


def test_v974_fragment_median():
    grains, _ = sph._charge(17)
    out = e.sizing(grains, [[0], [1, 2, 3]])
    assert out["equivalent_d50_m"] == pytest.approx(0.09 * 3 ** (1 / 3))
    assert (
        out["largest_mass_fraction"] == pytest.approx(0.75) and out["singletons"] == 1
    )


def test_v975_energy_reconstruction():
    with pytest.raises(ValueError, match="energy"):
        breaks(event() | {"released_j": 0.5})
    assert breaks(event())["released_j"] == pytest.approx(0.324)


def test_v976_break_clock():
    with pytest.raises(ValueError, match="clock"):
        breaks(event(tick=160))
    with pytest.raises(ValueError, match="clock"):
        breaks(event() | {"t": 0.00001})


def test_v977_simultaneous_edges():
    r = breaks(event(), event((0, 2)), event((0, 3)))
    assert len(r["pulses"]) == r["split_count"] == 1 and r["final"][0] == [0]
    assert r["first_split_tick"] == 1 and len(r["final"]) == 13


def test_v978_latent_damage():
    out = breaks(event(), event((0, 2), 2))
    assert out["initial"] == out["final"] and out["first_split_tick"] is None
    assert len(out["pulses"]) == 2 and out["released_j"] > 0


def test_v979_threshold_overrun():
    assert breaks(event())["overrun_j"] == pytest.approx(0.324 * (1 - 0.6**2))
    with pytest.raises(ValueError):
        breaks(event(strain=0.006))


def test_v980_restart_live_edges():
    with pytest.raises(ValueError, match="Stale"):
        breaks(event(), event(tick=2))
    with pytest.raises(ValueError, match="Stale"):
        breaks(event((1, 6)))


def test_v981_pair_connectivity():
    a = breaks(event(), event((0, 2)), event((0, 3)))
    b = breaks(event(), event((1, 2)), event((1, 3)))
    assert a["split_count"] == b["split_count"]
    assert e.topology_delta(a, b)["separated"] == [[1, 2], [1, 3]]


def csv(rows=None):
    records = rows or [
        "a,0,30,5,2,1,.1,.2",
        "b,.02,30,5,2,1,.1,.2",
        "c,.04,30,5,2,1,.1,.2",
    ]
    return (",".join(meter.HEADER) + "\n" + "\n".join(records)).encode()


def test_v982_meter_units():
    assert meter.parse_meter(csv())[0] == pytest.approx((0, pi, 3, pi / 30, 0.3))
    with pytest.raises(ValueError):
        meter.parse_meter(csv().replace(b"rpm", b"rps"))


def test_v983_measurement_identity():
    with pytest.raises(ValueError, match="Duplicate"):
        meter.parse_meter(csv().replace(b"b,", b"a,"))
    with pytest.raises(ValueError, match="increasing"):
        meter.parse_meter(csv().replace(b".02,", b".04,"))


def test_v984_uncertainty_screen():
    with pytest.raises(ValueError, match="measurement"):
        meter.parse_meter(csv().replace(b",.1,", b",-.1,"))
    with pytest.raises(ValueError):
        meter.parse_meter(csv().replace(b",30,", b",nan,"))


def test_v985_align_window():
    t = meter.parse_meter(csv().replace(b"b,.02,30", b"b,.02,60"))
    r = meter.clip_trace(t, 0.01, 0.03, 0.025)
    assert [p[1] for p in r] == pytest.approx([1.5 * pi, 2 * pi, 1.5 * pi])
    assert [p[0] for p in r] == pytest.approx([0.01, 0.02, 0.03])


def test_v986_dropout():
    t = meter.parse_meter(csv())
    with pytest.raises(ValueError, match="dropout"):
        meter.clip_trace(t, 0, 0.04, 0.015)
    with pytest.raises(ValueError, match="coverage"):
        meter.clip_trace(t, 0, 0.05, 1)


def test_v987_signed_work():
    assert meter.work_parts((0, -1, 2, 0, 0), (1, 1, 2, 0, 0)) == pytest.approx(
        (0.5, -0.5, 0)
    )
    assert meter.work_parts((0, -1, -1, 0, 0), (1, 1, 1, 0, 0)) == pytest.approx(
        (1 / 3, 0, 0)
    )


def test_v988_power_band():
    _, _, bound = meter.work_parts((0, 1, 2, 0.1, 0.15), (2, 1, 2, 0.1, 0.15))
    assert bound == pytest.approx(2 * (1.1 * 2.15 - 2))


def test_v989_phase_and_scope():
    r = meter.meter_report(csv(), 0, 0.04, 0, 0.1)
    assert r["phase_error_rad"] == pytest.approx(pi * 0.04)
    assert r["omega_rms_rad_s"] == pytest.approx(pi)
    assert r["unattributed_j"] == pytest.approx(3 * pi * 0.04 - 0.1)
    assert not r["within_speed_band"] and not r["applied"]


def test_v990_meter_provenance():
    a = meter.meter_report(csv(), 0, 0.04, pi, 0)
    b = meter.meter_report(csv().replace(b"c,", b"d,"), 0, 0.04, pi, 0)
    assert a["net_j"] == b["net_j"] and a["sha256"] != b["sha256"]
    assert (
        a["within_speed_band"]
        and meter.meter_report(None, 0, 0.04, pi, 0)["status"] == "missing_meter"
    )


@pytest.fixture(scope="module")
def packet(tmp_path_factory):
    raw = sph.simulate(sph.Case(frames=2, across=6, dem_hz=15360))
    root = tmp_path_factory.mktemp("coupling")
    src = root / "source.json"
    out = root / "projects" / "run.json"
    out.parent.mkdir()
    cli.write(src, raw)
    options = [str(src), str(out), "--start", "0", "--count", "1"]
    with patch.object(cli, "storage_root", return_value=root):
        cli.main(["run", *options])
    return raw, cli.read(out), root, options


def test_v991_budget_reconciliation(packet):
    r = deepcopy(packet[1]["runs"]["reciprocal"])
    assert abs(s.ledger(r)["transfer_error_j"]) < 1e-8
    r["work"]["shear_heat_j"] += 1.0
    with pytest.raises(ValueError, match="work"):
        s.ledger(r)


def test_v992_energy_peak(packet):
    r = packet[1]["runs"]["fine"]
    result = s.ledger(r)
    assert result["worst_j"] == next(
        p["residual_j"] for p in r["series"] if p["t_rel"] == result["worst_t_rel_s"]
    )
    assert (
        result["absolute_j"] >= abs(result["residual_j"]) - 1e-8
        and not result["whole_mill_closed"]
    )


def test_v993_internal_abs_torque(packet):
    r = deepcopy(packet[1]["runs"]["mid"])
    assert r["work"]["abs_exchange_nms"] < 1e-8
    r["work"]["abs_exchange_nms"] += 1
    with pytest.raises(ValueError, match="reaction"):
        s.ledger(r)


def test_v994_time_response(packet):
    r = packet[1]
    assert len(r["time"]["energy_orders"]) == 2
    assert r["time"]["energy_abs_j"] == [
        abs(r["diagnostics"][k]["energy"]["residual_j"])
        for k in ("reciprocal", "mid", "fine")
    ]
    assert (
        len(r["summary"]["time_rms_mm"]) == 2 and not r["summary"]["convergence_proven"]
    )


def test_v995_fragment_sensitivity(packet):
    data = deepcopy(packet[1])
    data["diagnostics"]["fine"]["fracture"]["final"][0].pop()
    result = s.study_time(data["runs"], data["diagnostics"])
    assert result["same_bond_set"] and not result["same_fragments"]


def test_v996_feedback_spring():
    f = w.Dispersed(sph.Case(across=6), 0.08, 1)
    f.p = [(0.0, 0.0, 0.0), (0.02, 0.0, 0.0)]
    f.v = [ZERO, ZERO]
    f.spin = [ZERO, ZERO]
    f.rebuild()
    stored = f.potential()
    f.advance()
    assert f.potential() < stored and f.work["spring_change_j"] == pytest.approx(
        f.potential() - stored
    )
    assert f.v[0][0] < 0 < f.v[1][0]


def test_v997_input_identity(packet):
    raw, r, *_ = packet
    wrong = deepcopy(r["runs"])
    wrong["fine"] = wrong["mid"]
    with pytest.raises(ValueError, match="partial"):
        s.closure(r["source"], raw, wrong, 0, 1)


def test_v998_step_budget(packet):
    raw = packet[0]
    with pytest.raises(ValueError, match="bounds"):
        s.review(raw, 0, 2)
    with pytest.raises(ValueError, match="Clock"):
        s.review(raw | {"step_hz": 3840}, 0, 1)


def test_v999_protect_original(packet):
    raw, _, root, options = packet
    original = (root / "source.json").read_bytes()
    with patch.object(cli, "storage_root", return_value=root):
        with pytest.raises(ValueError, match="overwrite"):
            cli.main(["run", *options])
        with pytest.raises(ValueError, match="separate"):
            cli.main(["run", options[0], str(root / "other")])
    assert (root / "source.json").read_bytes() == original
    assert cli.digest(cli.read(root / "source.json")) == cli.digest(raw)


def test_v1000_full_replay(packet):
    _, r, root, options = packet
    assert set(r["runs"]) == set(s.PLAN)
    with patch.object(cli, "storage_root", return_value=root):
        cli.main(["verify", *options])
        forged = root / "projects" / "forged.json"
        cli.write(forged, r | {"signed_off": True})
        with pytest.raises(ValueError, match="Scope"):
            cli.main(["verify", options[0], str(forged)])
