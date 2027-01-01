"""Synthetic geometry checks do not constitute on-site calibration."""

import json
import math

import pytest

from frametrace.cg_field import Source, digest
from frametrace.cg_optics import (
    Frame,
    appearance,
    bounds,
    cpu,
    extract,
    intrinsic,
    linear,
    photo,
    resize_K,
    trace_pitch,
)
from frametrace.cg_optics_geometry import (
    assess_alignment,
    board_points,
    calibrate,
    correspond,
    features,
    pair,
    plane,
    stereo,
)
from tools.cg_optics import inspect as run_plan

TAGS = {41488: 2, 37386: 50, 41486: 2540, 41487: 2540, 40962: 3200, 40963: 2400}


@pytest.fixture
def vision():
    pytest.importorskip("cv2")
    pytest.importorskip("numpy")
    return cpu()


def test_focal_plane_prior():
    a = intrinsic((3200, 2400), TAGS, 1)
    assert a["format_mm_estimate"] == [32.0, 24.0]
    assert a["K"][0][:3] == [5000, 0, 1599.5] and a["K"][1][2] == 1199.5
    assert a["distortion"] is None and a["fov_deg"][0] == pytest.approx(
        math.degrees(2 * math.atan(0.32))
    )
    b = intrinsic((3200, 2400), TAGS | {41486: 100, 41487: 100, 41488: 4}, 8)
    assert b["display_size"] == [2400, 3200] and b["fov_deg"] == a["fov_deg"][::-1]


@pytest.mark.parametrize(
    "change",
    [
        {41488: 1},
        {37386: float("inf")},
        {41487: 0},
        {41486: None},
        {40962: 99},
        {37386: True},
        {41486: 500},
    ],
)
def test_missing_optics(change):
    with pytest.raises(ValueError):
        intrinsic((3200, 2400), TAGS | change, 1)


def test_roi_shape():
    for box in (
        [-1, 0, 32, 32],
        [0, 0, 33, 32],
        [0, 0, 31, 32],
        [True, 0, 32, 32],
        [0, 0, 32.0, 32],
    ):
        with pytest.raises(ValueError):
            bounds(box, (32, 32))


def test_color_transfer(vision):
    cv, np = vision
    assert not cv.ocl.useOpenCL() and cv.getNumThreads() == 1
    a = np.array([[[0, 128, 255]]], np.uint8)
    assert np.allclose(linear(a), [[[0, 0.2158605, 1.0]]])
    with pytest.raises(ValueError):
        linear(a.astype(float))


def test_exposure(vision):
    _, np = vision
    for n in (0, 255):
        with pytest.raises(ValueError):
            appearance(np.full((44, 44, 3), n, np.uint8))
    out, mask = appearance(np.full((48, 48, 3), 100, np.uint8))
    assert out["observed_srgb_hex"] == "#646464" and out["roughness"] is None
    assert out["texture_axis_deg"] is None and mask["dark"].sum() == 0


def test_surface(vision):
    _, np = vision
    rgb = np.full((120, 120, 3), 150, np.uint8)
    rgb[:, 30:35] = [50, 45, 40]
    rgb[:, 50:55] = [110, 75, 35]
    rgb[:4] = 255
    data, maps = appearance(rgb)
    assert data["review_warm_pct"] == pytest.approx(100 * 5 / 120)
    assert data["review_dark_pct"] > 0 and data["clipped_pct"] > 0
    assert len(set(data["highpass_std_logY_sigma_1_4_12"])) == 3
    assert not maps["valid"][:4].any()
    patch = Frame(rgb, {"size": [120, 120], "camera": {"display_size": [480, 480]}})
    local = extract(patch, [0, 32, 480, 480])[0]
    assert local["analyzed_rect"] == [0, 8, 120, 120]
    assert local["texture_axis_deg"] == pytest.approx(90.0)
    with pytest.raises(ValueError):
        extract(patch, [0, 32, 32, 90])


def test_pitch(vision):
    pts = [[0, 2], [10, 3], [21, 2], [30, 2]]
    check = trace_pitch(pts, [100, 100])
    assert check["pitch_px"] == [10, 11, 9] and check["pitch_mm"] is None
    for invalid in (
        pts[:2],
        pts + [[0, 2]],
        pts + [[10, 30]],
        pts + [[90, 88]],
        pts + [[110, 2]],
    ):
        with pytest.raises(ValueError):
            trace_pitch(invalid, [100, 100])


def test_resize(vision):
    c = intrinsic([3200, 2400], TAGS, 1)
    assert resize_K(c, [800, 600])[0].tolist() == [1250.0, 0, 399.5]
    with pytest.raises(ValueError):
        resize_K(c, [800, 480])


def pair_images(np):
    im = np.random.default_rng(12).integers(20, 220, (240, 320, 3), np.uint8)
    right = np.roll(im, 5, axis=1)
    right[30:100, 50:90] = 48
    info = {
        "model": "body",
        "lens": "zoom",
        "size": [320, 240],
        "orientation": 1,
        "analysis_K": [[300.0, 0, 160], [0.0, 300.0, 120], [0.0, 0.0, 1]],
    }
    return (
        Frame(im, info | {"source_sha256": "left"}),
        Frame(right, info | {"source_sha256": "right"}),
    )


def test_repeat_geometry(vision):
    _, np = vision
    a, b = pair_images(np)
    x, y = correspond(features(a), features(b))
    assert len(x) > 24
    h = plane(x, y, a.info["size"])
    assert h["holdout_median_px"] < 0.02 and h["holdout_count"] + h["fit_count"] == len(
        x
    )
    assert h["homography"][0][2] == pytest.approx(5.0, abs=0.02)
    with pytest.raises(ValueError):
        pair(a, a, [0, 0, 260, 220])
    for key in ("lens", "size", "orientation", "analysis_K"):
        with pytest.raises(ValueError):
            pair(a, Frame(b.pixels, b.info | {key: None}), [0, 0, 200, 100])
    with pytest.raises(ValueError):
        features(Frame(np.zeros_like(a.pixels), a.info))


def test_change_and_visibility(vision):
    _, np = vision
    a, b = pair_images(np)
    h = np.eye(3)
    h[0, 2] = 5
    stats, maps = assess_alignment(a.pixels, b.pixels, h, [0, 0, 320, 240])
    assert stats["change_candidate_pct"] > 1 and not maps["valid"][:, -5:].any()
    assert maps["changed"][35:75, 50:79].mean() > 0.75
    h[0, 2] = 210
    with pytest.raises(ValueError):
        assess_alignment(a.pixels, b.pixels, h, [0, 0, 320, 240])


def test_heldout_registration(vision):
    _, np = vision
    pts = np.random.default_rng(3).uniform(1, 100, (90, 2))
    moved = pts + 3
    moved[::5] += 100
    for a, b in [
        (pts, moved),
        (pts[:10], pts[:10]),
        (pts * 0.01, pts * 0.01),
        (np.zeros_like(pts), pts),
    ]:
        with pytest.raises(ValueError):
            plane(a, b, [110, 110])


def test_parallax_gate(vision, monkeypatch):
    cv, np = vision
    rng = np.random.default_rng(5)
    cloud = rng.uniform([-2.0, -1.0, 4.0], [2.0, 1.0, 7.0], size=(350, 3))
    k = np.array([[800.0, 0.0, 640.0], [0.0, 800.0, 480.0], [0, 0, 1.0]])

    def project(x):
        return cv.projectPoints(cloud, np.zeros(3), np.array([x, 0.0, 0.0]), k, None)[
            0
        ].reshape(-1, 2)

    first = project(0.0)
    good = stereo(first, project(0.65), k, [1280, 960])
    assert (
        good["eligible"]
        and good["metres_per_unit"] is None
        and len(good["points_unit_baseline"]) > 300
    )
    assert not stereo(first, project(0.002), k, [1280, 960])["eligible"]

    # Retain legitimate depth even when a global homography cannot fit the scene.
    a, b = pair_images(np)
    for frame in (a, b):
        frame.info.update(size=[1280, 960], analysis_K=k.tolist())
    monkeypatch.setattr(
        "frametrace.cg_optics_geometry.correspond", lambda *args: (first, project(0.65))
    )
    data, masks = pair(a, b, [0, 0, 300, 180])
    assert data["pose"]["eligible"] and not masks and data["alignment"] is None
    with pytest.raises(ValueError):
        pair(a, b, [0, 0, -1, 22])


def board_data(vision):
    cv, np = vision
    k = np.array([[900.0, 0.0, 639.5], [0.0, 890.0, 479.5], [0.0, 0.0, 1.0]])
    world = np.zeros((9 * 6, 3), np.float32)
    world[:, :2] = np.mgrid[:9, :6].T.reshape(-1, 2) * 30.0
    d = np.array([-0.07, 0.02, 0.001, 0.002, 0.0])
    views = []
    for i in range(12):
        t = i * math.tau / 12
        rot = np.array([0.39 * math.sin(t), 0.38 * math.cos(t), 0.07 * math.cos(2 * t)])
        shift = np.array(
            [-120 + 134 * math.cos(t), -75 + 92 * math.sin(t), 516 + 38 * math.sin(t)]
        )
        corners = cv.projectPoints(world, rot, shift, k, d)[0].reshape(-1, 2)
        views.append(corners)
    return k, d, views


def test_board_detection(vision):
    _, np = vision
    i, j = np.indices((300, 420))
    rgb = np.where((i // 30 + j // 30) % 2, 255, 0).astype(np.uint8)
    rgb[:30, :] = rgb[-30:, :] = rgb[:, :30] = rgb[:, -30:] = 255
    raw = np.repeat(rgb[:, :, None], 3, axis=2)
    assert len(board_points(Frame(raw, {}), [11, 7])) == 77
    with pytest.raises(ValueError):
        board_points(Frame(np.zeros_like(raw), {}), [11, 7])


def test_brown_reprojection(vision):
    _, np = vision
    k, d, views = board_data(vision)
    result = calibrate([1280, 960], [9, 6], 30, views)
    assert result["within_limit"] and not result["signed_off"]
    assert np.allclose(result["K"], k, atol=0.01) and np.allclose(
        result["distortion"], d, atol=0.001
    )
    assert result["holdout_count"] == 27
    for data in (views[:4], views[:-1] + views[0:1], views[:-1] + [views[0][::-1]]):
        with pytest.raises(ValueError):
            calibrate([1280, 960], [9, 6], 30, data)
    views[-1][1::2, 0] += 10
    assert not calibrate([1280, 960], [9, 6], 30, views)["within_limit"]


def raw_jpg(dst):
    from PIL import Image

    image = Image.new("RGB", (320, 240), (100, 122, 144))
    data = Image.Exif()
    data[272] = "CAM"
    data[274] = 1
    data[34665] = {**TAGS, 40962: 320, 40963: 240, 40961: 1, 42036: "L"}
    image.save(dst, exif=data)


def test_source_tamper(vision, tmp_path):
    p = tmp_path / "input.jpg"
    raw_jpg(p)
    src = Source("input", "camera_original", p, digest(p))
    assert photo(src).pixels.shape == (60, 80, 3)
    p.write_bytes(b"changed")
    with pytest.raises(ValueError):
        photo(src)


def test_cli_roundtrip(vision, tmp_path, monkeypatch):
    monkeypatch.setattr("tools.cg_optics.storage_root", lambda: None)
    p = tmp_path / "input.jpg"
    raw_jpg(p)
    manifest = {
        "schema": "frametrace.optics/1",
        "sources": [
            {"id": "A", "kind": "camera_original", "file": p.name, "sha256": digest(p)}
        ],
        "patches": [{"source": "A", "id": "paint", "rect": [0, 0, 320, 240]}],
        "pairs": [],
        "rows": [],
    }
    plan = tmp_path / "in.json"
    plan.write_text(json.dumps(manifest))
    out = tmp_path / "out"
    baseline = run_plan(plan, out)
    assert baseline == run_plan(plan, out, True) and not baseline["signed_off"]
    assert "input.jpg" not in (out / "report.json").read_text()
    from tools.cg_optics_review import build

    monkeypatch.setattr("tools.cg_optics_review.storage_root", lambda: None)
    page = tmp_path / "review.html"
    build(plan, out, page)
    html = page.read_text()
    assert (
        "input.jpg" not in html and "data:image/png;base64," in html and "暗痕" in html
    )
    with pytest.raises(FileExistsError):
        build(plan, out, page)
    with pytest.raises(ValueError):
        build(plan, out, tmp_path / "index.js")
    layer = out / "paint.npz"
    original = layer.read_bytes()
    _, np = vision
    np.savez(layer, invalid=np.array([1]))
    with pytest.raises(ValueError, match="图层内容"):
        build(plan, out, tmp_path / "tampered.html")
    assert not (tmp_path / "tampered.html").exists()
    layer.write_bytes(original)
    with pytest.raises(FileExistsError):
        run_plan(plan, out)
    (out / "report.json").write_text("{}")
    with pytest.raises(ValueError):
        run_plan(plan, out, True)


def test_optics_grid(vision):
    from frametrace.cg_optics_geometry import optics_grid

    _, _, views = board_data(vision)
    fit = calibrate([1280, 960], [9, 6], 30, views)
    m = optics_grid(fit)
    assert m["sample_px"].shape == (37, 65, 2) and m["round_trip_error_px"].max() < 0.1
    with pytest.raises(ValueError):
        optics_grid(fit | {"within_limit": False})
    with pytest.raises(ValueError):
        optics_grid(fit | {"distortion": [-4.0, 0.0, 0.0, 0.0, 0.0]})
