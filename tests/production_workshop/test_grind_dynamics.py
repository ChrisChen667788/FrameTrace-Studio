import json
import math
from itertools import combinations

import pytest

from frametrace import grind_dynamics as grind


@pytest.fixture(scope="module")
def run():
    return json.loads(json.dumps(grind.simulate(), allow_nan=False))


def test_visible_time_and_motion(run):
    frames = run["frames"]
    assert len(frames) == 96
    assert run["fps"] * run["stats"]["substeps"] >= 288
    assert run["stats"]["warmup_s"] == pytest.approx(1.5)
    assert all(n > 0 for n in run["stats"]["impacts"].values())
    assert run["stats"]["peak_impact_m_s"] > 2.0
    assert grind.simulate(frames=4)["frames"] == frames[:4]
    # A ball must actually travel from near the floor to above the horizontal
    # shaft and descend again, not just appear in a different bin.
    history = {}
    for row in frames:
        for p in row:
            if p["kind"] == "ball":
                history.setdefault(p["id"], []).append(p["y"])
    assert history and all(len(track) == len(frames) for track in history.values())
    assert any(
        max(track[12:-12]) > 0.2 and min(track[:12]) < -0.5 and min(track[-12:]) < -0.4
        for track in history.values()
    )


def test_independent_overlap_audit(run):
    # Brute force, independent of the solver's contact enumeration / grid.
    peak = 0.0
    for number, row in enumerate(run["frames"]):
        theta = number * run["omega"] / run["fps"]
        for a, b in combinations(row, 2):
            distance = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
            peak = max(peak, a["r"] + b["r"] - distance)
        for p in row:
            x, y = p["x"], p["y"]
            peak = max(peak, math.hypot(x, y) + p["r"] - 1)
            for i in range(run["lifters"]):
                phase = theta + math.tau * i / run["lifters"]
                distance = math.hypot(x - math.cos(phase), y - math.sin(phase))
                peak = max(peak, p["r"] + run["lifter_radius"] - distance)
    assert peak == pytest.approx(run["stats"]["max_sample_overlap_m"], abs=1e-12)
    assert peak < 0.002


def test_lineage_mass_and_break_threshold(run):
    initial_mass = run["stats"]["mass_kg"]
    assert run["stats"]["mass_error_kg"] < 1e-10
    events = run["events"]
    assert run["stats"]["fractures"] == len(events) > 0
    assert any(isinstance(e["other"], int) for e in events)
    old = {}
    for number, row in enumerate(run["frames"], start=1):
        new = {p["id"]: p for p in row}
        assert len(new) == len(row)
        assert math.fsum(p["mass"] for p in row) == pytest.approx(
            initial_mass, abs=1e-11
        )
        here = [e for e in events if e["frame"] == number]
        if old:
            assert old.keys() - new.keys() == {e["parent"] for e in here}
            assert new.keys() - old.keys() == {
                child for e in here for child in e["children"]
            }
        for event in here:
            assert number - 2 < event["time_s"] * run["fps"] <= number - 1 + 1e-10
            assert event["lost_j"] > event["threshold_j"]
            parent = old[event["parent"]]
            assert parent["kind"] == "ore"
            assert event["threshold_j"] == pytest.approx(
                parent["mass"] * run["strength_j_kg"]
            )
            a, b = [new[k] for k in event["children"]]
            assert a["kind"] == b["kind"] == "fragment"
            assert a["mass"] + b["mass"] == parent["mass"]
            assert a["r"] ** 2 + b["r"] ** 2 == pytest.approx(parent["r"] ** 2)
        old = new


def test_head_on_impact_restitution_momentum_and_normal_loss():
    a = grind._Disc(0, "ore", 0.0495, 0, 0.05, 1, vx=-3)
    b = grind._Disc(1, "ball", -0.0495, 0, 0.05, 2, vx=1)
    speed, lost = grind._impact(a, b, 1, 0, 0.001, 1 / 288)
    assert speed == pytest.approx(4)
    assert a.x - b.x == pytest.approx(0.1)
    assert a.vx - b.vx == pytest.approx(0.47 * speed)
    assert a.vx + 2 * b.vx == pytest.approx(-1)
    assert lost == pytest.approx(5.5 - 0.5 * a.vx**2 - b.vx**2)
    velocities = (a.vx, b.vx)
    assert grind._impact(a, b, 1, 0, 0, 1 / 288) == (0, 0)
    assert (a.vx, b.vx) == velocities


def test_glancing_contact_friction_and_translation():
    a = grind._Disc(0, "ore", 0.05, 0, 0.05, 1, vx=-4, vy=8)
    b = grind._Disc(1, "ball", -0.05, 0, 0.05, 1)
    grind._impact(a, b, 1, 0, 0, 1 / 288)
    assert a.vy + b.vy == pytest.approx(8)
    assert a.spin == b.spin > 0
    assert 0 < b.vy <= 0.42 * b.mass * abs(b.vx) + 1e-10
    # No axial torque on the isolated system.
    assert sum(
        d.mass * (d.x * d.vy + 0.5 * d.r**2 * d.spin) for d in (a, b)
    ) == pytest.approx(0.4)


def test_split_conserves_momentum_and_pays_for_separation():
    p = grind._Disc(0, "ore", 0.3, 0.4, 0.05, 1, vx=1, vy=2, spin=4)
    assert not grind._split(p, [p], [], 1, (1, 0), grind.STRENGTH)
    ball = grind._Disc(1, "ball", 0, 0, 0.05, 1)
    assert not grind._split(ball, [ball], [], 2, (1, 0), 100)
    parts = grind._split(p, [p], [], 1, (1, 0), grind.STRENGTH + 1)
    assert len(parts) == 2
    for axis in ("x", "y", "vx", "vy"):
        assert sum(getattr(d, axis) * d.mass for d in parts) == pytest.approx(
            getattr(p, axis) * p.mass
        )

    def angular(d):
        return d.mass * ((d.x - p.x) * d.vy - (d.y - p.y) * d.vx + d.r**2 * d.spin / 2)

    def energy(d):
        return 0.5 * d.mass * (d.vx**2 + d.vy**2 + d.r**2 * d.spin**2 / 2)

    assert sum(map(angular, parts)) == pytest.approx(angular(p))
    assert sum(map(energy, parts)) <= energy(p) + 1


@pytest.mark.parametrize(
    "kw",
    [
        {"frames": 0},
        {"frames": 721},
        {"frames": True},
        {"fps": 0},
        {"fps": math.nan},
        {"fps": 121},
        {"seed": False},
        {"min_hz": 0},
        {"min_hz": math.inf},
        {"min_hz": 1153},
    ],
)
def test_invalid_controls(kw):
    with pytest.raises(ValueError):
        grind.simulate(**kw)


def test_grind_cache_drives_slurry_without_mutating_the_charge(run):
    from frametrace.grind_fluid import solve

    before = json.dumps(run, allow_nan=False)
    fluid = solve(run)
    assert json.dumps(run, allow_nan=False) == before
    assert fluid["fps"] == run["fps"]
    assert len(fluid["frames"]) == len(run["frames"])
    assert fluid["stats"]["max_relative_mass_error"] < 1e-12
    assert fluid["stats"]["max_speed_m_s"] > 0
    assert fluid["stats"]["max_surface_excursion_m"] > 0
    assert all(len(row["surface"]) == len(fluid["x"]) for row in fluid["frames"])
