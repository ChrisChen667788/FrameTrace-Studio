import math

import pytest

np = pytest.importorskip("numpy")
from frametrace.cg_surface_mesh import measure, reconstruct


def test_sphere_and_refinement():
    r = 0.2
    exact = 4 * math.pi * r**3 / 3
    errors = []
    for n in (12, 24, 48):
        v, f, info = reconstruct([(0, 0, 0)], r, n, 1.0)
        assert info["paired_edges"] * 2 == len(f) * 3
        assert len(v) - info["paired_edges"] + len(f) == 2
        errors.append(abs(info["volume_m3"] / exact - 1))
        assert info["nominal_m3"] == r**3
        assert info["difference_nominal"] > 1
    assert errors[0] > errors[1] > errors[2] and errors[-1] < 0.01


def test_plane_clips_sphere():
    v, _, info = reconstruct([(0, 0, 0.5)], 0.2, 48, 1.0)
    assert info["volume_m3"] == pytest.approx(2 * math.pi * 0.2**3 / 3, rel=0.02)
    assert v[:, 2].max() <= 0.5000001


def test_two_detached_regions_and_gap():
    v, f, row = reconstruct([(0, -0.3, 0), (0, 0.3, 0)], 0.14, 24, 1.0)
    assert row["support_components"] == 2 and row["multi_columns"] > 0
    assert not (abs(v[:, 1]) < 0.15).any()
    assert len(v) - row["paired_edges"] + len(f) == 4
    assert np.all(np.ptp(np.sign(v[f, 1]), axis=1) == 0)


@pytest.mark.parametrize(
    "kind", ["open", "duplicate", "flip", "negative", "reversed", "nan"]
)
def test_not_closed_or_nonfinite(kind):
    v, f, _ = reconstruct([(0, 0, 0)], 0.2, 12)
    if kind == "open":
        f = f[:-1]
    if kind == "duplicate":
        f = np.concatenate([f, f[:1]])
    if kind == "flip":
        f[0] = f[0, ::-1]
    if kind == "negative":
        f[0, 1] = -1
    if kind == "reversed":
        f = f[:, ::-1]
    if kind == "nan":
        v[2, 1] = np.nan
    with pytest.raises(ValueError):
        measure(v, f)


@pytest.mark.parametrize(
    "p,h,n,r",
    [
        ([], 0.12, 24, 1),
        ([(0, 0, 0)], 0.00001, 12, 1),
        ([(0, 0, 0)], 0.2, 17, 1),
        ([(0, 0, 0)], 0.2, 12, 1.2),
        ([(0, 0, 0.6)], 0.2, 12, 1),
    ],
)
def test_reject_invalid_or_unresolved(p, h, n, r):
    with pytest.raises(ValueError):
        reconstruct(p, h, n, r)
