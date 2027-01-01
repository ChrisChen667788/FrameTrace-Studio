"""Read back real orthographic geometry without using the nominal positions for fitting."""

import pytest

from frametrace.geometry_next.datum_reconstruction import recover
from frametrace.geometry_next.datum_review import AXES


def example(mirror=False):
    ref = [[1, 2, 3], [6, 1, 4], [2, 7, -3], [3, 6, 9]]
    signs = [-1 if mirror else 1, 1, 1]
    views = {}
    for i, (name, basis) in enumerate(AXES.items()):
        scale = i + 1
        points = []
        for p in ref:
            points.append(
                [
                    300
                    + scale
                    * (p[abs(k) - 1] * signs[abs(k) - 1] - 5)
                    * (1 if k > 0 else -1)
                    for k in basis
                ]
            )
        views[name] = {
            "points_px": points,
            "px_per_mm": scale,
            "center_px": [300, 300],
            "origin_mm": [5, 5, 5],
        }
    return views, ref


@pytest.mark.parametrize("mirror", [True, False])
def test_invert_all_axis_orders(mirror):
    views, ref = example(mirror)
    report = recover(views, ref, 0.5)
    assert not report["inconsistent_axes"] and report["mirror_suspected"] == mirror
    assert all(q["delta_mm"] == 0 for q in report["baselines"])
    for r, p in zip(report["points"], ref, strict=True):
        assert r["position_mm"] == [p[0] * (-1 if mirror else 1), *p[1:]]
        assert all(len(q["measurements_mm"]) == 4 for q in r["axes"])


def test_one_false_view_cannot_silently_average_out():
    views, ref = example()
    views["bottom"]["points_px"][1][0] += 5
    report = recover(views, ref, 0.25)
    assert report["inconsistent_axes"] == ["B.X"]
    assert report["mirror_suspected"] is None
    assert report["points"][1]["axes"][0]["common_mm"] is None
