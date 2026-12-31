"""Synthetic colors with known distributions. No GPU, model or live traffic."""

from time import perf_counter

import pytest
from PIL import Image

from frametrace.scene_metrics import measure, motion


def write(tmp_path, im, mask):
    paths = tmp_path / "image.png", tmp_path / "mask.png"
    im.save(paths[0])
    mask.save(paths[1])
    return paths


def test_subject_distribution_and_margins(tmp_path):
    # 二十个主体像素，第 1、10、19 个分别对应 P05、P50、P95。
    im = Image.new("RGB", (40, 8), "white")
    mask = Image.new("L", im.size, 127)
    for i, value in enumerate([2, 3] + [48] * 8 + [180] * 8 + [252, 253]):
        pos = 4 + i % 10, 2 + i // 10
        im.putpixel(pos, (value,) * 3)
        mask.putpixel(pos, 128)
    out = measure(*write(tmp_path, im, mask))
    assert out["subject_pct"] == 6.25
    assert out["min_margin_px"] == 2
    assert out["min_margin_pct"] == 10
    assert out["shadow_clip_pct"] == out["highlight_clip_pct"] == 5
    assert (out["luma_p05"], out["luma_p50"], out["luma_p95"]) == (2, 48, 252)
    assert out["luma_span"] == 250


@pytest.mark.parametrize("size", [(1, 4), (4, 1), (2, 2)])
def test_edge_has_no_wraparound(tmp_path, size):
    im = Image.frombytes("L", size, bytes([20, 40, 100, 200])).convert("RGBA")
    mask = Image.frombytes("L", size, bytes([0, 0, 255, 255])).convert("RGB")
    out = measure(*write(tmp_path, im, mask))
    assert out["edge_contrast"] == (120 if size == (2, 2) else 60)
    assert out["min_margin_px"] == out["min_margin_pct"] == 0


def test_solid_red_ring_counts_bore(tmp_path):
    im = Image.new("RGB", (5, 5), "black")
    im.paste("red", (1, 1, 4, 4))
    im.paste("white", (2, 2, 3, 3))
    mask = Image.new("L", im.size)
    mask.paste(255, (1, 1, 4, 4))
    mask.paste(0, (2, 2, 3, 3))
    out = measure(*write(tmp_path, im, mask.convert("RGBA")))
    assert out["luma_p50"] == 54
    assert out["luma_span"] == 0
    assert out["edge_contrast"] == (12 * 54 + 4 * 201) / 16


@pytest.mark.parametrize(
    "bad_mask,match",
    [
        (Image.new("L", (4, 4), 0), "同时"),
        (Image.new("L", (4, 4), 255), "同时"),
        (Image.new("L", (4, 5)), "分辨率"),
        (Image.new("RGB", (4, 4), "red"), "颜色通道"),
        (Image.new("I;16", (4, 4)), "8 位"),
    ],
)
def test_reject_invalid_mask(tmp_path, bad_mask, match):
    with pytest.raises(ValueError, match=match):
        measure(*write(tmp_path, Image.new("RGB", (4, 4)), bad_mask))


def test_reject_non_png_and_transparent_input(tmp_path):
    a, b = write(tmp_path, Image.new("RGBA", (5, 5)), Image.new("L", (5, 5)))
    with pytest.raises(ValueError, match="不透明"):
        measure(a, b)
    a.write_bytes(b"invalid")
    with pytest.raises(ValueError, match="解码"):
        measure(a, b)


def test_fhd_measurement_timing(tmp_path, record_property):
    size = (1920, 1080)
    im = Image.new("RGB", size, "#161616")
    mask = Image.new("L", size)
    rect = (480, 270, 1440, 810)
    im.paste("#dddddd", rect)
    mask.paste(255, rect)
    paths = write(tmp_path, im, mask)
    start = perf_counter()
    out = measure(*paths)
    elapsed = perf_counter() - start
    record_property("elapsed_s", elapsed)
    print(f"1920x1080 measurement {elapsed:.3f}s")
    assert out["subject_pct"] == 25 and out["edge_contrast"] == 199
    assert out["width"] == 1920 and out["height"] == 1080


def test_motion_wrap_and_rates():
    seq = [[179, 0, 50, 0.6], [-180, 0, 51, 0.61], [-179, 0, 50, 0.63]]
    assert motion(seq) == {
        "frames": 3,
        "travel_deg": 2.0,
        "peak_deg_per_s": 24.0,
        "peak_accel_deg_per_s2": 0.0,
        "peak_focal_mm_per_s": 24.0,
        "peak_fill_pct_per_s": 48.0,
    }


def test_motion_direction_change_has_acceleration():
    seq = [[0, 0, 50, 0.6], [0, 1, 50, 0.6], [0, 0, 50, 0.6]]
    assert motion(seq, 10)["peak_accel_deg_per_s2"] == 200
    assert motion([seq[0]] * 3)["travel_deg"] == 0


@pytest.mark.parametrize(
    "bad",
    [
        [0, 90, 0, 0.6],
        [180, 0, 50, 0.7],
        [0, 0, 50, float("nan")],
        [0, 0, True, 0.6],
        [],
    ],
)
def test_invalid_camera(bad):
    row = [0, 0, 50, 0.6]
    with pytest.raises(ValueError):
        motion([row, bad, row])
    with pytest.raises(ValueError):
        motion([row] * 3, fps=0)
