"""801–850. Explicit, non-parametric tests of the dynamics research goals."""

import json
from copy import deepcopy
from dataclasses import replace
from itertools import combinations
from math import fsum, pi, sqrt
from types import SimpleNamespace

import pytest

from frametrace import cg_dynamics_next as report
from frametrace import cg_dynamics_next_motion as m
from frametrace import cg_dynamics_next_volume as vol
from frametrace import cg_dynamics_next_wet as wet
from frametrace import cg_fluid as sph
from tools import cg_dynamics_next as cli

X = (1.0, 0.0, 0.0)
Z = (0.0, 0.0, 1.0)
ZERO = m.ZERO


def sphere(p=ZERO, v=ZERO, spin=ZERO):
    return m.Ball(p, v, 0.1, 2.0, spin)


def test_v801_inertia():
    b = sphere((0.2, 0, 0), (0, 2, 0), (0, 0, 5))
    assert b.inertia == pytest.approx(0.008)
    assert b.energy() == pytest.approx(4.1)
    assert b.angular() == pytest.approx((0, 0, 0.84))
    with pytest.raises(ValueError):
        sphere((0, float("nan"), 0))


def test_v802_radial_root():
    b = sphere((0.9 - 1e-9, 0, 0), (10, 0, 0))
    assert m.radial_time(b) == pytest.approx(1e-10, abs=1e-17)
    assert m.radial_time(sphere((0.9, 0, 0), (-1, 0, 0))) == pytest.approx(1.8)
    assert m.radial_time(sphere((0.9, 0, 0), (0, 1, 0))) is None


def test_v803_endcap_clock():
    assert m.cap_time(sphere((0, 0, 0.2), (0, 0, -2))) == pytest.approx(0.3)
    assert m.cap_time(sphere(v=X)) is None
    with pytest.raises(ValueError):
        m.cap_time(sphere((0, 0, 0.41)))


def test_v804_first_event():
    b = sphere(v=(0.9, 0, 0.4))
    assert m.first_hit(b, 0.9) is None
    assert m.first_hit(b, 1.2) == (1.0, "rim")
    assert m.first_hit(replace(b, v=(1, 0, 0.4)), 1.2)[1] == "barrel"


def test_v805_stick_slide():
    stick, heat = m.tangent(X, 4, 0.5)
    assert stick == (-0.25, 0.0, 0.0) and heat == 0.125
    slide, heat = m.tangent(X, 4, 0.1)
    assert slide == (-0.1, 0.0, 0.0) and heat == pytest.approx(0.08)


def test_v806_rolling_contact():
    b = sphere((0.9, 0, 0), (1, 1, 0), (0, 0, 10))
    after, row = m.contact(b, X, 2.0, 0.5, 0)
    assert after.spin == b.spin and row["slip_loss"] == 0
    assert after.arm_velocity((0.1, 0, 0)) == pytest.approx((0, 2, 0))


def test_v807_driving_and_braking():
    b = sphere((0.9, 0, 0), X)
    forward, a = m.contact(b, X, 2, 0.2, 0)
    reverse, c = m.contact(b, X, -2, 0.2, 0)
    assert forward.spin[2] == pytest.approx(-reverse.spin[2])
    assert a["wall_work"] == c["wall_work"] > 0
    _, d = m.contact(replace(b, v=(1, 3, 0)), X, 2, 0.2, 0)
    assert d["wall_work"] < 0 and d["slip_loss"] > 0


def test_v808_spin_accounts_for_lever():
    b = sphere((0.9, 0, 0), X)
    after, r = m.contact(b, X, 2, 0.2, 0)
    assert r["missing_without_spin"][2] == pytest.approx(-0.04)
    assert after.angular()[2] - b.angular()[2] == pytest.approx(0.4)
    assert r["angular_error"] < 1e-12 and r["spin_change"][2] == pytest.approx(0.04)


def test_v809_normal_restitution():
    b = sphere((0, 0, 0.4), (0, 0, 2))
    after, r = m.contact(b, Z, 0, 0, 0.5)
    assert after.v == (0, 0, -1) and r["normal_loss"] == 3.0
    assert r["energy_error"] == r["power_error"] == 0
    with pytest.raises(ValueError):
        m.contact(after, Z, 0, 0, 0.5)


def test_v810_rim_split():
    b = sphere(v=(0.9, 0, 0.4))
    end, events, _ = m.drift(b, 1, 2)
    assert [e["normal"] for e in events] == [X, Z]
    assert all(e["region"] == "rim" for e in events)
    assert end.v[0] == end.v[2] == 0 and end.v[1] > 0
    assert end.energy() - b.energy() == pytest.approx(
        fsum(e["wall_work"] - e["slip_loss"] - e["normal_loss"] for e in events)
    )


def test_v811_remaining_flight():
    b = sphere(v=Z)
    end, events, _ = m.drift(b, 1.5, 0, 0, 1)
    assert [e["t"] for e in events] == pytest.approx([0.4, 1.2])
    assert end.p == pytest.approx((0, 0, -0.1)) and end.v == Z


def test_v812_sustained_support():
    b = sphere((0.9, 0, 0), (0, 0.9, 0))
    final, events, force = m.drift(b, pi / 2, 0)
    assert final.p == pytest.approx((0, 0.9, 0))
    assert force == pytest.approx((-1.8, -1.8, 0)) and events == []
    assert final.energy() == pytest.approx(
        b.energy()
    ) and final.angular() == pytest.approx(b.angular())


def test_v813_runaway_collision_guard():
    with pytest.raises(ValueError, match="refine"):
        m.drift(sphere(v=(0, 0, 100)), 0.5, 0, e=1, limit=3)
    with pytest.raises(ValueError, match="Outside"):
        m.drift(sphere((0.91, 0, 0)), 1, 0)


def test_v814_sphere_tunnelling():
    a = sphere((-0.5, 0, 0), (10, 0, 0))
    b = sphere((0.5, 0, 0), (-10, 0, 0))
    assert m.sphere_time(a, b, 0.1) == pytest.approx(0.04)
    assert m.sphere_time(a, b, 0.01) is None
    assert m.sphere_time(a, replace(b, p=(0.5, 0.3, 0)), 0.1) is None


def test_v815_elastic_exchange():
    a, b = sphere((-0.1, 0, 0), X), sphere((0.1, 0, 0))
    left, right, slip, normal = m.collide(a, b, 1, 0)
    assert left.v == ZERO and right.v == X and slip == normal == 0
    with pytest.raises(ValueError, match="Separating"):
        m.collide(left, right)


def test_v816_rough_unequal_spheres():
    a, b = sphere((-0.1, 0, 0), (2, 1, 0)), m.Ball((0.2, 0, 0), ZERO, 0.2, 3)
    u, v, friction, impact = m.collide(a, b, 0.4, 0.5)
    assert friction > 0 and impact > 0 and u.spin != v.spin
    assert m.add(u.angular(), v.angular()) == pytest.approx(
        m.add(a.angular(), b.angular())
    )
    assert a.energy() + b.energy() - u.energy() - v.energy() == pytest.approx(
        friction + impact
    )


def test_v817_swept_extent():
    bounds = m.swept_bounds(sphere((0.3, 0, 0), (-3, 0, 2)), 0.2)
    assert bounds[0] == pytest.approx((-0.4, 0.4)) and bounds[2] == pytest.approx(
        (-0.1, 0.5)
    )


def test_v818_broadphase():
    items = [
        sphere((-0.2, 0, 0), X),
        sphere((0.4, 0, 0)),
        sphere((0.4, 0.5, 0)),
        sphere((-0.6, 0, 0), (-1, 0, 0)),
    ]
    actual = list(m.candidates(items, 0.5))
    assert actual == [(0, 1)]
    assert all(
        (i, j) in actual
        for i, j in combinations(range(4), 2)
        if m.sphere_time(items[i], items[j], 0.5) is not None
    )


def test_v819_overlap_and_bond_exclusion():
    items = [sphere(), sphere((0.18, 0, 0))]
    with pytest.raises(ValueError, match="overlap"):
        m.sphere_time(*items, 1)
    assert m.forecast(items, 1)["initial_overlap"][0][0] == pytest.approx(0.02)
    assert m.forecast(items, 1, [(1, 0)])["initial_overlap"] == []


def test_v820_ordered_forecast():
    items = [
        sphere((-0.5, 0, 0), X),
        sphere((0.2, 0, 0)),
        sphere((0.5, 0, 0), (-1, 0, 0)),
    ]
    forecasts = m.forecast(items, 0.55)["possible"]
    assert forecasts[0][1:3] == (1, 2)
    assert forecasts[0][0] == pytest.approx(0.1) and forecasts[0][-1] > 0


def test_v821_cap_integral():
    whole = vol.sphere_volume(0.1)
    assert vol.cap(0.1, -0.2) == 0 and vol.cap(0.1, 0) == pytest.approx(whole / 2)
    assert vol.cap(0.1, 0.08) + vol.cap(0.1, -0.08) == pytest.approx(whole)


def test_v822_union():
    assert vol.intervals([(0, 0.1), (-0.1, 0.1), (0.09, 0.18), (0.2, 0.3)]) == [
        [-0.1, 0.18],
        [0.2, 0.3],
    ]
    with pytest.raises(ValueError):
        vol.intervals([(0.3, 0.2)])


def test_v823_wall_trim():
    roof = vol.wet_column(0.8, 0, [(0, (0.8, -0.55, 0))], 0.2)
    assert roof[0] == pytest.approx((-0.6, -0.35))
    assert vol.wet_column(0, 0, [(0, (0.4, -0.2, 0))], 0.2) == []


def test_v824_submerged_chord():
    length, first, extra = vol.intersect(-0.2, 0.5, [[-1, 0.1], [0.3, 0.9]])
    assert length == pytest.approx(0.5)
    assert first == pytest.approx((-0.03 + 0.16) / 2)
    assert extra == pytest.approx(0.2)


def test_v825_volume_and_centroid():
    body = sphere()
    wet = vol.displace(body, [(0, ZERO)], 0.2, 32)
    assert wet["volume_m3"] == pytest.approx(4 * pi / 3000)
    assert wet["centroid"] == pytest.approx(ZERO, abs=1e-12)
    dry = vol.displace(body, [], 0.2, 32)
    assert dry["centroid"] is None and dry["fraction"] == 0


def test_v826_hidden_air():
    centres = [(0, (0, -0.09, 0)), (1, (0, 0.09, 0))]
    d = vol.displace(sphere(), centres, 0.05, 32)
    assert d["multi_rays"] > 0 and d["hidden_air_m3"] > 0 and 0 < d["fraction"] < 1


def test_v827_lift_moment():
    body = sphere()
    sub = {"volume_m3": 0.001, "centroid": (0.05, 0, 0)}
    arm, force = vol.buoyancy(body, sub, 0.01)
    after = body.impulse(arm, force)
    assert after.angular()[2] == pytest.approx(0.05 * 0.001 * 0.01 * sph.RHO * sph.G)
    with pytest.raises(ValueError):
        vol.buoyancy(body, sub | {"centroid": (1, 0, 0)}, 0.01)


def test_v828_barycentric_hull():
    points = [(0, (0, 0, 0)), (1, (1, 0, 0)), (2, (0, 0, 1))]
    assert dict(vol.stencil((0.2, 0.5, 0.3), points)) == pytest.approx(
        {0: 0.5, 1: 0.2, 2: 0.3}
    )
    assert vol.stencil((0.7, 0.5, 0.7), points) is None
    assert dict(vol.stencil((0.2, 0.5, 0), points)) == pytest.approx({0: 0.8, 1: 0.2})


def test_v829_reaction_stencil():
    liq = SimpleNamespace(p=[ZERO, (0.1, 0, 0)], v=[ZERO, ZERO], mass=1)
    sub = {"volume_m3": 0.001, "centroid": (0.05, 0, 0)}
    result = vol.reciprocal(sphere(), liq, sub, 0.01, [(0, 0.5), (1, 0.5)])
    assert result["torque_error_nms"] < 1e-12 and result["exchange_work_j"] > 0
    assert liq.v == [ZERO, ZERO]
    with pytest.raises(ValueError, match="angular"):
        vol.reciprocal(sphere(), liq, sub, 0.01, [(0, 1)])


def test_v830_displacement_distribution():
    liq = sph.Liquid(sph.Case(across=6))
    grain = sph._charge(17)[0][0]
    grain.p = (0, -0.65, 0)
    rows = vol.profile(liq, [grain], 16)
    sums = report.dispersion(rows)
    assert sums["wet_bodies"] == 1 and sums["displaced_m3"] > 0
    assert len(sums["no_reaction_stencil"]) + sums["virtual_reactions"] == 1


@pytest.fixture(scope="module")
def source():
    return sph.simulate(sph.Case(frames=3, across=6, dem_hz=15360))


@pytest.fixture(scope="module")
def review(source, tmp_path_factory):
    from unittest.mock import patch

    root = tmp_path_factory.mktemp("restart")
    src = root / "source.json"
    cli.write(src, source)
    out = root / "projects" / "snapshot.json"
    out.parent.mkdir()
    with patch.object(cli, "storage_root", return_value=root):
        cli.main(["run", str(src), str(out), "--start", "0", "--count", "1"])
    return cli.read(out)


def test_v831_restart(source):
    water, grains, bonds, case = wet.restore_trial(source, 1, 960, 0.08, 1)
    assert case.fluid_hz == 960 and water.state() == source["frames"][1]["fluid"]
    assert [g.row(i) for i, g in enumerate(grains)] == source["frames"][1]["particles"]
    assert len(bonds) == 72 and all(w == ZERO for w in water.spin)
    with pytest.raises(ValueError):
        wet.restore_trial(source, 1, 600, 0.08, 1)


def test_v832_spin_storage():
    water = wet.SpinWater(sph.Case(across=6), 0.08, 1)
    water.spin[0] = (0, 0, 3)
    assert water.energy() == pytest.approx(4.5 * water.inertia)
    assert water.angular() == pytest.approx(3 * water.inertia)
    assert wet.orbital(water.p, water.v, water.mass) == 0


def test_v833_exchange_work_and_torque():
    water = wet.SpinWater(sph.Case(across=6), 0.08, 1)
    grain = sph._charge(17)[0][0]
    grain.p = (0.15, -0.57, 0.02)
    old_p = water.momentum()
    before = grain.v
    impulse = water.couple(grain)
    measured = m.add(water.momentum(), old_p, -1)
    assert m.add(measured, impulse) == pytest.approx(ZERO, abs=1e-10)
    assert water.work["solid_exchange_nms"] == pytest.approx(
        m.cross(grain.p, impulse)[2]
    )
    assert water.work["solid_exchange_j"] == pytest.approx(
        grain.mass * (m.dot(grain.v, grain.v) - m.dot(before, before)) / 2
    )
    assert water.volume_seconds > 0 and water.lift == pytest.approx(
        water.volume_seconds * sph.G * sph.RHO
    )


def test_v834_pair_torque():
    # Central pressure and gravity do not generate an internal couple. A
    # tangential pair interaction can, even if net internal force is zero.
    case = sph.Case(across=6)
    resting = wet.SpinWater(case, 0, 1)
    resting.advance()
    assert abs(resting.work["viscous_torque_nms"]) < 1e-12
    moving = wet.SpinWater(case, 0, 1)
    moving.v = [(-p[1], p[0], 0.0) for p in moving.p]
    moving.advance()
    assert moving.work["viscous_torque_nms"] < 0


def test_v835_wall_linear_impulse():
    water = wet.SpinWater(sph.Case(across=6), 0.08, 1)
    water.v = [(0, 0, 1.0)] * len(water.v)
    before = water.momentum()
    water.advance()
    expected = m.add(before, (0, -sph.G * water.mass * len(water.p) * water.dt, 0))
    assert water.counters["cap"] > 0 and water.wall[2] < 0
    assert water.momentum() == pytest.approx(m.add(expected, water.wall), abs=1e-10)


def test_v836_cfl_trip():
    water = wet.SpinWater(sph.Case(), 0.08, 1)
    water.v[0] = (40, 0, 0)
    with pytest.raises(ValueError, match="CFL"):
        water.advance()


def test_v837_coupled_restart_trace(review):
    base = review["runs"]["base"]
    assert len(base["series"]) == 20 and base["series"][-1]["t_rel"] == pytest.approx(
        1 / 24
    )
    assert base["samples"][0]["t"] == 1 / 24 and len(base["samples"][0]["xyz"]) == 54
    assert base["samples"][0]["momentum_error_ns"] < 1e-8
    assert base["zero_initial_spin"] is True


def test_v838_full_water_energy_accounting(review):
    d = review["runs"]["base"]
    w = d["work"]
    # The initial state of this short fixture is stationary.
    expected = w["exchange_j"] + w["kick_j"] + w["wall_j"] - w["normal_j"] - w["slip_j"]
    assert w["wall_j"] > 0 and d["samples"][-1]["spin_energy_j"] <= expected
    assert abs(d["samples"][-1]["energy_error_j"]) < 1e-8
    budget = report.wall_budget(d)
    assert not budget["physical_energy_closed"]
    with pytest.raises(ValueError):
        report.wall_budget(d | {"work": w | {"normal_j": -1}})


def test_v839_separate_unresolved_internal_moment(review):
    d = review["runs"]["base"]
    w = d["work"]
    expected = w["viscous_torque_nms"] + w["fluid_exchange_nms"]
    assert d["samples"][0]["delta_water_l_minus_wall_gravity_nms"] == pytest.approx(
        expected, abs=1e-10
    )
    # With endcap-only contacts, the two transverse lever arms coincide.
    assert d["contacts"]["barrel"] == d["contacts"]["rim"] == 0
    assert abs(w["orbital_only_deficit_nms"]) < 1e-12
    # Add an explicit radial hit. The missing orbital term is stored as spin.
    liquid = wet.SpinWater(sph.Case(across=6), 0.08, 1)
    x, y, z = liquid.p[0]
    scale = (1 - liquid.dx / 2) / sqrt(x * x + y * y)
    liquid.p[0] = (x * scale, y * scale, z)
    liquid.v[0] = (x, y, 0)
    liquid.rebuild()
    liquid.advance()
    assert liquid.counters["barrel"] + liquid.counters["rim"] > 0
    assert abs(liquid.work["orbital_only_deficit_nms"]) > 1e-4
    assert liquid.work["orbital_only_deficit_nms"] == pytest.approx(
        -liquid.inertia * fsum(spin[2] for spin in liquid.spin)
    )
    assert report.wall_budget(d)["internal_torque_defect_nms"] == pytest.approx(
        expected + w["solid_exchange_nms"]
    )
    assert not report.wall_budget(d)["physical_torque_closed"]


def test_v840_counterfactual_friction(review):
    c = review["friction"]
    smooth = review["runs"]["smooth"]
    assert smooth["work"]["wall_j"] == 0 and smooth["work"]["slip_j"] == 0
    assert c["wall_work_delta_j"] < 0 and c["envelope_rms_mm"] > 0
    assert smooth["contacts"]["cap"] + smooth["contacts"]["barrel"] > 0


def test_v841_cluster_duration():
    alerts = report.closest_spacing(
        [
            {"t_rel": i / 10, "min_spacing_h": x}
            for i, x in enumerate((0.3, 0.08, 0.02, 0.1, 0.09))
        ]
    )
    assert alerts == [
        {"first_s": 0.1, "last_s": 0.2, "min_h": 0.02, "closed": True},
        {"first_s": 0.4, "last_s": 0.4, "min_h": 0.09, "closed": False},
    ]


def test_v842_maxima_across_window(review):
    d = deepcopy(review["runs"]["base"])
    d["samples"].append(d["samples"][0] | {"angular_error_nms": -0.3})
    assert report.limits(d)["max_readback"]["angular_error_nms"] == 0.3
    with pytest.raises(ValueError):
        report.limits(d | {"peak_ratio": sph.COMPRESSION_LIMIT + 0.01})


def test_v843_single_axis_lock(review):
    a, b = review["runs"]["base"], review["runs"]["mid"]
    with pytest.raises(ValueError, match="Confounded"):
        report.compare(a, b | {"source": "swapped"}, "rate")
    with pytest.raises(ValueError, match="Confounded"):
        report.compare(a, b | {"controls": b["controls"] | {"seed": 22}}, "rate")


def test_v844_spatial_and_envelope_metrics(review):
    a = review["runs"]["base"]
    b = deepcopy(review["runs"]["mid"])
    b["samples"][0]["xyz"] = deepcopy(a["samples"][0]["xyz"])
    b["samples"][0]["xyz"][0][1] += 0.001
    b["samples"][0]["surface"] = [v - 0.002 for v in a["samples"][0]["surface"]]
    comparison = report.compare(a, b, "rate")
    assert comparison["max_solid_mm"] == pytest.approx(1)
    assert comparison["solid_rms_mm"] == pytest.approx(1 / sqrt(54))
    assert comparison["envelope_rms_mm"] == pytest.approx(2)
    b["samples"][0]["t"] += 0.01
    with pytest.raises(ValueError, match="phase"):
        report.compare(a, b, "rate")


def test_v845_fracture_divergence(review):
    a, b = review["runs"]["base"], review["runs"]["mid"]
    left = a | {"events": [{"pair": [1, 2], "t": 0.01}, {"pair": [2, 3], "t": 0.02}]}
    right = b | {"events": [{"pair": [2, 3], "t": 0.021}, {"pair": [5, 7], "t": 0.02}]}
    contrast = report.compare(left, right, "rate")
    assert contrast["bond_symdiff"] == [[1, 2], [5, 7]]
    assert contrast["largest_common_break_shift_ms"] == pytest.approx(1)


def test_v846_nondecreasing_error_guard(review):
    cases = [review["runs"][k] for k in ("base", "mid", "fine")]
    assert report.slope(2, 1) == 1 and report.slope(0, 1) is None
    assert report.slope(1, 2) < 0
    assert not report.convergence(cases)["convergence_proven"]
    with pytest.raises(ValueError, match="doubling"):
        report.convergence(cases[::-1])


def test_v847_immersion_sensitivity(review):
    d = review["immersion"]
    assert (d["axis"], d["from"], d["to"]) == ("shells", 1, 2)
    assert d["lift_delta_ns"] != 0
    for k in ("base", "volume"):
        group = review["runs"][k]
        assert group["lift_ns"] == pytest.approx(
            sph.G * sph.RHO * group["volume_time_m3s"]
        )


def test_v848_geometry_repeats(review):
    row = review["snapshots"][0]
    assert set(row["probes"]) == {"8", "16", "32", "wide"}
    coarse = row["probes"]["8"]["grains"]
    mid = row["probes"]["16"]["grains"]
    assert row["l1_volume_difference_m3"]["8_to_16"] == pytest.approx(
        fsum(
            abs(x["volume_m3"] - y["volume_m3"])
            for x, y in zip(coarse, mid, strict=True)
        )
    )
    assert row["l1_volume_difference_m3"]["support_change"] > 0


def test_v849_source_guard(source):
    before = report.digest(source)
    with pytest.raises(ValueError, match="restart"):
        report.review(source, 1, 2)
    with pytest.raises(ValueError):
        report.review(source | {"stats": source["stats"] | {"broken": 1000}}, 0, 1)
    assert report.digest(source) == before


def test_v850_cli_rebuild(source, review, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "storage_root", lambda: tmp_path)
    output = tmp_path / "projects" / "report.json"
    output.parent.mkdir()
    src = tmp_path / "source.json"
    cli.write(src, source)
    args = [str(src), str(output), "--start", "0", "--count", "1"]
    cli.write(output, review)
    cli.main(["verify", *args])
    with pytest.raises(ValueError, match="overwrite"):
        cli.main(["run", *args])
    data = cli.read(output)
    assert (
        not data["signed_off"]
        and not data["calibrated"]
        and data["simulation_updates"] == []
    )
    data["signed_off"] = True
    output.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="mismatch"):
        cli.main(["verify", *args])
