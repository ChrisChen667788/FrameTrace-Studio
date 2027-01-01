"""Analytic counterexamples for axial momentum, power and projection diagnostics."""

import json
from copy import deepcopy

import pytest

from frametrace.cg_fluid import Case, simulate
from frametrace.cg_phase import PhaseLiquid
from frametrace.cg_phase_torque import observe
from tools import cg_phase_torque as cli


def wall(w):
    return PhaseLiquid(Case(omega=w), friction=0.2)


@pytest.mark.parametrize("omega,sign", [(2, 1), (-2, -1)])
def test_wall_work_can_balance_despite_torque_gap(omega, sign):
    liq = wall(omega)
    mass = liq.mass
    row = observe(liq, (1, 0, 0), (1, 0, 0))
    impulse = 0.2 * mass * sign
    assert row["wall_radius_m"] == 1
    assert row["centre_radius_m"] == 1 - liq.dx / 2
    assert row["contact_angular_impulse_nms"] == pytest.approx(impulse)
    assert row["fluid_delta_l_nms"] == pytest.approx((1 - liq.dx / 2) * impulse)
    assert row["unresolved_nms"] == pytest.approx(-liq.dx / 2 * impulse)
    assert row["work_j"] == pytest.approx(omega * impulse)
    assert row["slip_j"] == pytest.approx(mass * (2 * 0.2 - 0.5 * 0.2**2))
    assert row["energy_error_j"] == pytest.approx(0)
    assert row["angular_error_nms"] == pytest.approx(0)


def test_stationary_wall_and_projection_not_a_motor():
    liq = wall(0)
    row = observe(liq, (1.01, 0, 0), (1, 0.3, 0))
    assert row["work_j"] == 0 and row["slip_j"] > 0
    assert row["projection_nms"] == pytest.approx(
        (1 - liq.dx / 2 - 1.01) * liq.mass * 0.3
    )
    assert row["arm_difference_nms"] == pytest.approx(0.2 * liq.mass * liq.dx / 2)
    assert row["wall_reaction_nms"] == pytest.approx(0.2 * liq.mass)
    assert row["unresolved_nms"] != pytest.approx(0)


def test_endcap_lever_and_rim_common_tangent():
    liq = wall(2)
    cap = observe(liq, (0.3, 0, 0.6), (0, 0, 1))
    assert cap["region"] == "end" and cap[
        "contact_angular_impulse_nms"
    ] == pytest.approx(0.3 * 0.2 * liq.mass)
    assert cap["unresolved_nms"] == pytest.approx(0)
    corner = observe(liq, (1, 0, 0.6), (1, 0, 1))
    assert corner["region"] == "rim"
    assert corner["contact_angular_impulse_nms"] == pytest.approx(
        liq.mass * 0.2 * 2**0.5
    )
    assert corner["arm_difference_nms"] == pytest.approx(
        -liq.dx / 2 * corner["contact_angular_impulse_nms"]
    )
    assert corner["energy_error_j"] == pytest.approx(0)


def test_braking_impact_and_noncontact():
    liq = wall(2)
    braking = observe(liq, (1, 0, 0), (1, 3, 0))
    assert braking["work_j"] < 0 and braking["slip_j"] > 0
    free = observe(liq, (0, 0, 0), (1, 3, 0))
    assert free["region"] == "free" and free["work_j"] == free["unresolved_nms"] == 0
    with pytest.raises(ValueError):
        observe(liq, (float("inf"), 0, 0), (1, 0, 0))


def test_independently_reject_wrong_motor_work(monkeypatch):
    liq = wall(2)
    original = liq.bound

    def broken(pos, v):
        final = original(pos, v)
        liq.motor_work += 0.1
        return final

    monkeypatch.setattr(liq, "bound", broken)
    with pytest.raises(ValueError, match="identities"):
        observe(liq, (1, 0, 0), (1, 0, 0))


def test_replay_does_not_weaken_original_cache_checks(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "storage_root", lambda: tmp_path)
    raw = simulate(Case(frames=3, across=6))
    initial = deepcopy(raw)
    doc = cli.report(raw)
    assert raw == initial
    assert doc["start_states"] == 2 and not doc["angular_closure_proven"]
    assert not doc["signed_off"] and not doc["continuous_history"]
    source = tmp_path / "src.json"
    out = tmp_path / "projects" / "result.json"
    out.parent.mkdir()
    cli.write(source, raw)
    cli.main(["run", str(source), str(out)])
    cli.main(["verify", str(source), str(out)])
    with pytest.raises(ValueError):
        cli.main(["run", str(source), str(out)])
    doc["angular_closure_proven"] = True
    out.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="不一致"):
        cli.main(["verify", str(source), str(out)])
    raw["stats"]["max_cfl"] = 0.8
    with pytest.raises(ValueError):
        cli.report(raw)


def test_regional_ledgers_separate_arms_and_reject_post_edit(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "storage_root", lambda: None)
    src = tmp_path / "source.json"
    report = tmp_path / "torque.json"
    parts = tmp_path / "regions.json"
    cli.write(src, simulate(Case(frames=3, across=6)))
    args = [str(src), str(report), "--regions", str(parts)]
    cli.main(["run", *args])
    cli.main(["verify", *args])
    groups = cli.read(parts)["forward"]
    total = cli.read(report)["summaries"]["forward"]["sum"]
    for k, v in total.items():
        assert sum(r["sum"][k] for r in groups.values()) == pytest.approx(v, abs=1e-11)
    assert groups["end"]["sum"]["arm_difference_nms"] == 0
    parts.write_text("{}")
    with pytest.raises(ValueError, match="分区"):
        cli.main(["verify", *args])
