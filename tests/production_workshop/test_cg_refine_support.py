"""No normal acceleration at a resting wall, no adhesion to a receding body."""

import pytest

from frametrace import cg_refine as model
from frametrace import cg_refine_support as wall
from frametrace.cg_fluid import Case
from frametrace.mill_3d import ZERO
from tools import cg_refine_support as cli


@pytest.mark.parametrize(
    ("x", "v", "a", "expected"),
    [
        ((0.9, 0, 0.4), ZERO, (4, 6, 7), (-4, 0, -7)),
        ((0, -0.9, -0.4), ZERO, (4, -6, -7), (0, 6, 7)),
        ((0.9, 0, 0.4), (-1, 0, -1), (4, 6, 7), ZERO),
        ((0.9, 0, 0.4), ZERO, (-4, 6, -7), ZERO),
        ((0.899999, 0, 0.399999), ZERO, (4, 6, 7), ZERO),
        ((0.9, 0, 0), (0, 1, 0), (4, 6, 7), (-4, 0, 0)),
    ],
)
def test_support_is_unilateral(x, v, a, expected):
    assert wall.support(x, v, a, 0.2) == pytest.approx(expected)


def test_persistent_contact_with_gravity():
    # A single resting point on the bed. There are no pair forces.
    def bed(cls):
        liq = cls(Case(frames=2))
        liq.p = [(0.0, -1 + liq.dx / 2, 0.0)]
        liq.v = [ZERO]
        liq.rebuild()
        liq.advance()
        return liq

    source = bed(model.MeteredLiquid)
    trial = bed(wall.SupportedLiquid)
    assert source.p == trial.p and trial.v == [ZERO]
    assert trial.wall == pytest.approx(source.wall)
    assert trial.count == 1
    assert trial.support_ns == pytest.approx(trial.mass * model.G * trial.dt)
    assert source.fluid_wall_loss > 0
    assert trial.fluid_wall_loss == 0


def test_support_replay_not_accepted_as_source(monkeypatch, tmp_path):
    project = tmp_path / "projects"
    project.mkdir()
    monkeypatch.setattr(cli, "storage_root", lambda: tmp_path)
    baseline = model.study(Case(frames=2))
    cache, dest = project / "source.json", project / "support.json"
    cli.write(cache, baseline)
    cli.main(["report", str(cache), str(dest)])
    cli.main(["verify", str(cache), str(dest)])
    result = cli.read(dest)
    assert result["reference_digest"] == model.digest(cli.read(cache))
    assert result["support_substeps"] > 0
    assert result["absolute_reaction_ns"] > 0
    assert result["trial"]["impulse_error_ns"] <= 1e-6
    assert not result["calibrated"] and not result["convergence_proven"]
    assert not result["signed_off"] and not result["trial"]["energy"]["closed"]
    with pytest.raises(ValueError, match="scope"):
        model.verify(result["trial"])
    with pytest.raises(ValueError, match="已有结果"):
        cli.main(["report", str(cache), str(dest)])


def test_single_axis_contrast_and_swap(monkeypatch, tmp_path, capsys):
    import json

    root = tmp_path / "projects" / "paired"
    root.mkdir(parents=True)
    monkeypatch.setattr(cli, "storage_root", lambda: tmp_path)
    controls = [model.study(Case(frames=2, fluid_hz=hz)) for hz in (480, 768, 960)]
    runs = [wall.experiment(c) for c in controls]
    for source, run in zip(controls, runs, strict=True):
        hz = source["case"]["fluid_hz"]
        cli.write(root / f"sph-8-{hz}.json", source)
        cli.write(root / f"support-8-{hz}.json", run)
    cli.main(["time", str(root), str(root)])
    series = json.loads(capsys.readouterr().out)
    assert series["experiment"]["levels"] == [480, 768, 960]
    assert not series["convergence_proven"]
    assert series["experiment"]["input_signatures"] == [
        model.digest(r["trial"]) for r in runs
    ]
    with pytest.raises(ValueError, match="baseline"):
        wall.compare(controls, runs[::-1], "fluid_hz")
    runs[-1]["delta"]["different_pairs"] += 1
    with pytest.raises(ValueError, match="delta"):
        wall.compare(controls, runs, "fluid_hz")


def test_projection_separates_incident_and_supported_impulse():
    # Unit mass, speed 1 outward prior to a +2 outward kick at the rim.
    # The trial kinetic decrement is 4.5 J. Initial impact accounts for
    # 0.5 J, cancelling the artificial normal acceleration accounts for 4 J.
    assert (
        wall._supported_loss((0.9, 0, 0), (1, 0, 0), (0.91, 0, 0), (3, 0, 0), 0.2, 1)
        == 4
    )
    assert (
        wall._supported_loss((0.8, 0, 0), (1, 0, 0), (0.91, 0, 0), (3, 0, 0), 0.2, 1)
        == 0
    )
    # Simultaneous radial and cap contacts, both at rest.
    assert (
        wall._supported_loss((0.9, 0, -0.4), ZERO, (0.91, 0, -0.42), (3, 0, -4), 0.2, 1)
        == 12.5
    )
    assert (
        wall._supported_loss((0.9, 0, 0), (-1, 0, 0), (0.91, 0, 0), (3, 0, 0), 0.2, 1)
        == 0
    )


def test_split_replays_identical_trajectory(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setattr(cli, "storage_root", lambda: tmp_path)
    source = model.study(Case(frames=2))
    inp, out = root / "input.json", root / "split.json"
    cli.write(inp, source)
    cli.main(["split", str(inp), str(out)])
    cli.main(["split-verify", str(inp), str(out)])
    result = cli.read(out)
    assert result["reference_digest"] == result["replay_digest"] == model.digest(source)
    assert result["affected_particle_steps"] > 0
    assert result["support_projection_estimate_j"] > 0
    assert result["remaining_impact_estimate_j"] >= 0
    assert result["remaining_impact_estimate_j"] + result[
        "support_projection_estimate_j"
    ] == pytest.approx(source["energy"]["losses_j"]["fluid_wall"])
    assert result["adjusted_estimate_j"] == pytest.approx(
        source["energy"]["unattributed_j"] - result["support_projection_estimate_j"]
    )
    assert not result["closed"]
    source["samples"][-1]["xyz"][0][0] += 0.001
    with pytest.raises(ValueError, match="differ"):
        wall.split_ledger(source)
