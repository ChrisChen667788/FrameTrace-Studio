"""Synthetic datum controls from six calibrated orthographic cameras.

The observations are generated from explicit camera axes. The displacement
oracles below come from the known translation, reflection and scale inputs.
No production projection helper is used to manufacture the expected pixels.
"""

from copy import deepcopy
from itertools import combinations
from math import dist

import pytest

# Basis vectors point right and down on screen. Each camera has its own
# magnification and calibration, deliberately away from the world origin.
CAMERAS = {
    "front": ((1, 0, 0), (0, 0, -1), 2.0),
    "back": ((-1, 0, 0), (0, 0, -1), 2.5),
    "right": ((0, 1, 0), (0, 0, -1), 3.0),
    "left": ((0, -1, 0), (0, 0, -1), 3.5),
    "top": ((1, 0, 0), (0, -1, 0), 4.0),
    "bottom": ((1, 0, 0), (0, 1, 0), 4.5),
}


def views_for(points):
    """Build a fresh JSON-compatible camera observation packet for X209."""
    views = {}
    for i, (name, (right, down, scale)) in enumerate(CAMERAS.items()):
        origin = [11 + i, 13 - i, 5 + 2 * i]
        center = [640 + 2 * i, 360 - 3 * i]
        pixels = []
        for point in points:
            delta = [x - y for x, y in zip(point, origin, strict=True)]
            pixels.append(
                [
                    px + scale * sum(u * v for u, v in zip(delta, axis, strict=True))
                    for px, axis in zip(center, (right, down), strict=True)
                ]
            )
        views[name] = {
            "center_px": center,
            "origin_mm": origin,
            "px_per_mm": scale,
            "points_px": pixels,
        }
    return views


@pytest.fixture
def points():
    return [[9, 10, 4], [25, 10, 4], [9, 42, 4], [9, 10, 12]]


@pytest.fixture
def compare():
    from frametrace.geometry_next.datum_review import compare as run

    return run


def indexed(report):
    assert report["manufacturing_approved"] is False
    assert len(report["baselines"]) == 6
    assert len(report["projections"]) == 24
    records = {(r["view"], r["datum"]): r for r in report["projections"]}
    assert set(records) == {(view, i) for view in CAMERAS for i in range(4)}
    return records


def test_asymmetric_calibrations_and_unchanged_input(points, compare):
    observed = views_for(points)
    assert observed["front"]["points_px"][0] == [636, 362]
    assert observed["back"]["points_px"][1] == [609.5, 364.5]
    assert observed["top"]["points_px"][2] == [624, 216]
    data = (points, deepcopy(points), observed)
    original = deepcopy(data)
    result = compare(*data, 0.01, 0.25)
    assert data == original
    assert result["state"] == "review"
    assert result["mirrored"] is False
    assert result["offset_mm"] == pytest.approx([0] * 4)
    for row in indexed(result).values():
        assert row["error_px"] == pytest.approx(0)
        assert row["exceeded"] is False


def test_two_shifted_datums_localized_by_visible_axes(points, compare):
    measured = deepcopy(points)
    measured[1][0] += 0.5
    measured[3][2] -= 0.25
    views = views_for(measured)
    result = compare(points, measured, views, 0.01, 0.25)
    assert result["state"] == "blocked"
    assert result["mirrored"] is False
    assert result["offset_mm"] == pytest.approx([0, 0.5, 0, 0.25])
    for (view, datum), row in indexed(result).items():
        scale = CAMERAS[view][2]
        error = 0
        if datum == 1 and view not in ("right", "left"):
            error = scale * 0.5
        elif datum == 3 and view not in ("top", "bottom"):
            error = scale * 0.25
        assert row["error_px"] == pytest.approx(error)
        assert row["exceeded"] is (error > 0.25)


@pytest.mark.parametrize("view", CAMERAS)
def test_single_view_pixel_drift_with_exact_world_geometry(points, compare, view):
    views = views_for(points)
    pixel = views[view]["points_px"][2]
    pixel[0] += 0.375
    pixel[1] -= 0.5
    result = compare(points, deepcopy(points), views, 0.01, 0.6)
    assert result["state"] == "blocked"
    assert result["offset_mm"] == pytest.approx([0] * 4)
    rows = indexed(result)
    assert [key for key, row in rows.items() if row["exceeded"]] == [(view, 2)]
    assert rows[view, 2]["error_px"] == pytest.approx(0.625)


def test_rigid_translation_keeps_six_lengths_and_pixel_controls(points, compare):
    moved = [[x + 0.375, y - 0.5, z] for x, y, z in points]
    assert lengths(moved) == lengths(points)
    result = compare(points, moved, views_for(points), 0.5, 0.25)
    assert result["state"] == "blocked"
    assert result["mirrored"] is False
    assert result["offset_mm"] == pytest.approx([0.625] * 4)
    assert all(not row["exceeded"] for row in indexed(result).values())


def lengths(coords):
    return [dist(a, b) for a, b in combinations(coords, 2)]


def test_mirror_alone_blocks_inside_numerical_limits(points, compare):
    # Compress Z first. The reflection moves the high point by less than the
    # allowed offset, so parity alone must block this export.
    points[3][2] = 4 + 1 / 256
    reflected = [[x, y, 8 - z] for x, y, z in points]
    assert lengths(reflected) == lengths(points)
    result = compare(points, reflected, views_for(points), 0.01, 0.25)
    assert result["state"] == "blocked"
    assert result["mirrored"] is True
    assert max(result["offset_mm"]) < 0.01
    assert all(not row["exceeded"] for row in indexed(result).values())


def test_scaled_baseline_exceeds_limit_while_endpoints_do_not(points, compare):
    enlarged = deepcopy(points)
    enlarged[0][0] -= 1 / 128
    enlarged[1][0] += 1 / 128
    assert lengths(enlarged)[0] - lengths(points)[0] == 1 / 64
    result = compare(points, enlarged, views_for(points), 0.01, 0.25)
    assert max(result["offset_mm"]) < 0.01
    assert result["mirrored"] is False
    assert result["state"] == "blocked"
    assert all(not row["exceeded"] for row in indexed(result).values())


def test_global_scale_change(points, compare):
    x0, y0, z0 = points[0]
    scaled = [[2 * x - x0, 2 * y - y0, 2 * z - z0] for x, y, z in points]
    result = compare(points, scaled, views_for(scaled), 0.01, 0.25)
    assert result["state"] == "blocked"
    assert result["mirrored"] is False
    assert result["offset_mm"] == pytest.approx([0, 16, 32, 8])
    indexed(result)


@pytest.mark.parametrize("side", [0, 1])
def test_reject_coplanar_reference_or_export(points, compare, side):
    pair = [deepcopy(points), deepcopy(points)]
    pair[side][3] = [25, 42, 4]
    with pytest.raises(ValueError):
        compare(*pair, views_for(points), 0.05, 0.5)


@pytest.mark.parametrize("missing", CAMERAS)
def test_missing_view_cannot_silently_reduce_coverage(points, compare, missing):
    views = views_for(points)
    del views[missing]
    with pytest.raises(ValueError):
        compare(points, deepcopy(points), views, 0.05, 0.5)


@pytest.mark.parametrize("scale", [0, -1, True, float("nan"), float("inf")])
def test_reject_invalid_scale(points, compare, scale):
    views = views_for(points)
    views["right"]["px_per_mm"] = scale
    with pytest.raises(ValueError):
        compare(points, deepcopy(points), views, 0.05, 0.5)
