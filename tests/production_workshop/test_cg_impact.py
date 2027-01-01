import math

import pytest

from frametrace.cg_impact import bounded_pair, first_hit, impact


@pytest.mark.parametrize(
    "p,v,region",
    [
        ((0.8, 0, 0), (2, 1, 0.1), "radial"),
        ((0.2, 0.1, 0.32), (0.5, 0.3, 1), "end"),
        ((0.9, 0, 0.4), (1, -1, 2), "simultaneous"),
        ((0.9, 0, -0.4), (1, 0.5, -1), "simultaneous"),
        ((0.8, 0, 0.30), (1, 0, 1), "simultaneous"),
    ],
)
@pytest.mark.parametrize("omega", [-1, 0, 3])
def test_ledger(p, v, region, omega):
    h = first_hit(p, v, 0.2, 0.1)
    assert h["region"] == region
    record = impact(p, v, h, 0.1, 2, omega)
    assert record["slip_j"] >= 0 and record["loss_j"] >= 0
    assert abs(record["mismatch_nms"]) < 1e-12
    assert abs(record["energy_error_j"]) < 1e-12
    assert record["work_j"] == pytest.approx(-omega * record["reaction_nms"])
    assert record["slip_after_m_s"] >= -1e-12


def test_centre_and_order():
    assert first_hit((0, 0, 0), (0, 0, 0), 1, 0.1) is None
    assert first_hit((0.9, 0, 0.4), (-0.2, 0, -0.1), 0.1, 0.1) is None
    hit = first_hit((0, 0, 0), (1, 0, 2), 1, 0.1)
    assert hit["another_plane"] and hit["region"] == "end" and hit["time"] == 0.2
    with pytest.raises(ValueError):
        first_hit((1, 0, 0), (0, 0, 1), 1, 0.1)


def test_spin_and_zero_friction():
    p, v = (0, 0, 0), (3, 0.1, 0)
    hit = first_hit(p, v, 0.4, 0.1)
    for mu in (0, 0.45):
        out = impact(p, v, hit, 0.1, 4, 1, (2, 0.3, 0.5), mu)
        assert abs(out["mismatch_nms"]) < 1e-12 and abs(out["energy_error_j"]) < 1e-12
        if not mu:
            assert out["slip_j"] == out["spin_nms"] == 0


@pytest.mark.parametrize(
    "s,t,ca,cb",
    [
        (0.0, 0.0, 1, 2),
        (-0.2, 0.7, 2.0, 2.0),
        (3.0, -4.0, 0.1, 0.2),
        (1.0, 0.25, 0.03, 1.0),
        (1.5, -1.0, 1.0, 0.0),
    ],
)
def test_pair_maximum_dissipation(s, t, ca, cb):
    m = 1.7
    x, y = bounded_pair(s, t, ca, cb, m)
    assert abs(x) <= ca and abs(y) <= cb
    for impulse, limit, g in [
        (x, ca, s - (3.5 * x + y) / m),
        (y, cb, t - (3.5 * y + x) / m),
    ]:
        if limit == 0:
            continue
        if math.isclose(abs(impulse), limit):
            assert g * impulse >= -1e-12
        else:
            assert abs(g) < 1e-12
