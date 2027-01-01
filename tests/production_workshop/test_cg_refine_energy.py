"""Physical imbalance is preserved even on an exact numerical identity."""

from copy import deepcopy
from math import fsum

import pytest

from frametrace import cg_refine as model
from frametrace import cg_refine_energy as work
from frametrace.cg_fluid import Case
from frametrace.mill_3d import Grain
from tools import cg_refine_energy as cli


@pytest.fixture(scope="module")
def pair():
    case = Case(frames=2)
    source = model.study(case)
    meter = work.WorkMeter()
    observed = model.study(case, meter=meter)
    return source, observed, meter


def test_nonintrusive_replay(pair):
    source, observed, meter = pair
    assert source == observed
    report = meter.report(observed)
    assert (
        not report["closed"] and not report["calibrated"] and not report["signed_off"]
    )
    assert report["case_digest"] == model.digest(source)
    assert report["max_abs_identity_error_j"] < 1e-7
    start, end = report["samples"]
    assert start["original_j"] == fsum(start["cumulative_j"].values()) == 0
    assert end["original_j"] == pytest.approx(source["energy"]["unattributed_j"])
    assert abs(end["original_j"]) > 1e-3
    assert end["cumulative_j"]["fluid_kick"] < 0
    assert end["cumulative_j"]["solid_kick"] < 0
    assert end["midpoint_estimate_j"] == pytest.approx(
        end["original_j"]
        + end["contact_midpoint_change_j"]
        - 0.5 * end["cumulative_j"]["viscous_rule"]
    )
    with pytest.raises(ValueError, match="fresh"):
        model.study(Case(frames=2), meter=meter)


def test_missing_projection_is_detected(pair):
    _, observed, meter = pair
    broken = deepcopy(meter)
    assert abs(broken.history[-1]["wall_projection"]) > 1e-6
    broken.history[-1]["wall_projection"] = 0.0
    with pytest.raises(ArithmeticError, match="Discrete work mismatch"):
        broken.report(observed)


def test_prescribed_motion_midpoint():
    meter = work.WorkMeter()
    meter.dt = 0.25
    g = Grain((0, 0, 0), (2, 0, 0), 0.06, 2900, 1)
    g.mass = 1.0
    meter.begin([g], [g.v])
    # Fixed liner and pure braking force. Loss measured with initial v is
    # 2 J, exact loss for the constant force in this interval is 1.5 J.
    meter.record(0, None, (1, 0, 0), 0.0, (-4, 0, 0))
    g.v = (1, 0, 0)
    meter.end([g])
    assert meter.mid_shift == 0.5
    assert meter.contact_shift == 1
    assert meter.kick == -0.5
    assert meter.elastic_work == 0


def test_full_document_must_match(pair):
    source, _, _ = pair
    changed = deepcopy(source)
    changed["samples"][-1]["xyz"][0][0] += 0.001
    with pytest.raises(ValueError, match="Replayed"):
        work.replay(changed)


def test_cli_readback_and_substitution(pair, tmp_path, monkeypatch):
    source, observed, meter = pair
    project = tmp_path / "projects"
    project.mkdir()
    monkeypatch.setattr(cli, "storage_root", lambda: tmp_path)
    cache, out = project / "source.json", project / "work.json"
    cli.write(cache, source)
    with pytest.raises(SystemExit):
        cli.main(["report", str(cache), str(tmp_path / "outside.json")])
    cli.main(["report", str(cache), str(out)])
    assert cli.read(out) == meter.report(observed)
    with pytest.raises(ValueError, match="已有结果"):
        cli.main(["report", str(cache), str(out)])
    # Modify only the report, keeping the resource-intensive source replay fixed.
    canonical = meter.report(observed)
    monkeypatch.setattr(cli, "replay", lambda _: canonical)
    cli.main(["verify", str(cache), str(out)])
    fake = project / "other.json"
    cli.write(fake, {**canonical, "closed": True})
    with pytest.raises(ValueError, match="复算结果不一致"):
        cli.main(["verify", str(cache), str(fake)])


def test_linked_row_preserves_stretched_nonadjacent_pair():
    case = Case(frames=2)
    grains = [
        Grain((-0.7, 0, 0), (0, 0, 0), 0.06, 2900, 1),
        Grain((0, 0, 0), (0, 0, 0), 0.06, 2900, 1),
        Grain((0.6, 0, 0), (0, 0, 0), 0.06, 2900, 1),
        Grain((0.1205, 0, 0), (1, 0, 0), 0.06, 2900, 1),
    ]
    assert model.wall_and_contact(grains, {}, case) == (0, 0, 0, 0)
    terms = model.wall_and_contact(grains, {(1, 3): 0.12}, case)
    assert terms == model.wall_and_contact([grains[1], grains[3]], {(0, 1): 0.12}, case)
    assert terms[3] > 0
