"""Orthographic silhouette probes and failures that must not yield a hidden position."""

import pytest

from frametrace.geometry_next.visible_panel import measure, read_frame

BOUNDS = [-36, -30, 0, 36, 30, 6]
HOLES = [
    {
        "id": "H01",
        "x": 8,
        "y": 6,
        "d": 16,
        "depth": 6,
        "z": 0,
        "internal": True,
        "tilt": 0,
    }
]


def image(dx=0, mask=0, view="top"):
    np = pytest.importorskip("numpy")
    y, x = np.ogrid[:96, :128]
    body = (abs(x - 63.5) < 36) & (abs(y - 47.5) < 30)
    cy = 47.5 - 6 if view == "top" else 47.5 + 6
    hole = ((x - (71.5 + dx)) ** 2 + (y - cy) ** 2 < 8**2) & (x >= mask)
    return (body & ~hole).astype("u1") * 255


@pytest.mark.parametrize("name", ["top", "bottom"])
def test_views(name):
    report = measure(image(view=name), name, BOUNDS, HOLES, 1)
    assert report["state"] == "review" and not report["handedness_verified"]
    assert report["features"][0]["center_px"] == [71.5, 41.5 if name == "top" else 53.5]
    assert not report["manufacturing_approved"]


@pytest.mark.parametrize("mask", [71, 80])
def test_cover_removes_permission_to_report_center(mask):
    report = measure(image(mask=mask), "top", BOUNDS, HOLES, 1)
    f = report["features"][0]
    assert report["state"] == "blocked" and report["unexpected_pixels"] > 0
    assert f["status"] == "occluded_or_missing" and "center_px" not in f


def test_in_plane_movement_detected_when_perimeter_unchanged():
    r = measure(image(dx=3), "top", BOUNDS, HOLES, 1)
    assert r["edge_delta_px"] == [0] * 4 and r["features"][0]["offset_px"] == 3
    assert r["state"] == "blocked" and r["features"][0]["status"] == "displaced"


def test_edge_views_are_not_hole_observations():
    np = pytest.importorskip("numpy")
    alpha = np.zeros((96, 128), dtype="u1")
    alpha[42:48, 28:100] = 255
    r = measure(alpha, "front", BOUNDS, HOLES, 1)
    assert r["state"] == "review" and r["features"] == [
        {"id": "H01", "status": "edge_on"}
    ]


def test_unexpected_slot_in_opaque_material():
    alpha = image()
    alpha[29:32, 35:39] = 0
    r = measure(alpha, "top", BOUNDS, HOLES, 1)
    assert r["missing_pixels"] == 12 and r["state"] == "blocked"


def test_distorted_or_masked_center():
    alpha = image()
    alpha[41:43, 71:73] = 255
    f = measure(alpha, "top", BOUNDS, HOLES, 1)["features"][0]
    assert f["status"] == "partial_or_distorted" and "center_px" not in f


def test_reject_unsuitable_opaque_or_cropped_frame(tmp_path):
    from PIL import Image

    alpha = image()
    p = tmp_path / "source.png"
    Image.new("RGB", (128, 96)).save(p)
    with pytest.raises(ValueError, match="透明底"):
        read_frame(p, "top", BOUNDS, HOLES, 1)
    with pytest.raises(ValueError):
        measure(alpha, "top", BOUNDS, HOLES, 8)
    with pytest.raises(ValueError):
        measure(alpha, "top", BOUNDS, [HOLES[0] | {"depth": 4}], 1)
    with pytest.raises(ValueError):
        measure(alpha * 0, "top", BOUNDS, HOLES, 1)
    with pytest.raises(ValueError):
        measure(alpha, "perspective", BOUNDS, HOLES, 1)
