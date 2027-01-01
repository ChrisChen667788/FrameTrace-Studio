"""Cropped EXR round trips, tampering, omitted passes and gamut diagnostics."""

import os
from pathlib import Path

import pytest

from frametrace.cg_negative import open_linear, store_linear
from frametrace.cg_negative_layers import (
    bounds,
    diagnose,
    insert,
    read_layers,
    write_layers,
)
from frametrace.fusion import sha
from tools.cg_negative_layers import package


@pytest.fixture
def layers():
    np = pytest.importorskip("numpy")
    pytest.importorskip("OpenEXR", minversion="3.5")
    data = np.arange(24, dtype="f").reshape(4, 6)
    return {
        "Beauty.R": -data,
        "Beauty.G": data / 2,
        "Beauty.B": data * 3,
        "Depth.Z": data,
        "Normal.X": -data / 24,
        "Normal.Y": data / 24,
        "Normal.Z": data * 0,
    }


@pytest.mark.parametrize(
    "bad",
    [
        [1, 1, 10, 1],
        [-1, 0, 1, 1],
        [1, 2, 0, 5],
        [1.0, 1, 1, 1],
        [0, True, 1, 1],
        [0, 0, 4, 9],
    ],
)
def test_bounds(bad):
    with pytest.raises(ValueError):
        bounds([10, 8], bad)


@pytest.mark.parametrize("compression", ["ZIP", "PIZ"])
def test_layers_and_insert(tmp_path, layers, compression):
    import numpy as np

    p = tmp_path / "layers.exr"
    pin = "f" * 64
    receipt = write_layers(p, [10, 8], [2, 3, 6, 4], 42, pin, layers, compression)
    planes, manifest = read_layers(p, receipt["sha256"])
    assert manifest["rect"] == [2, 3, 6, 4] and all(
        np.array_equal(layers[k], v) for k, v in planes.items()
    )
    with pytest.raises(ValueError):
        open_linear(p)
    with pytest.raises(ValueError):
        write_layers(p, [10, 8], [2, 3, 6, 4], 42, pin, layers)
    with pytest.raises(ValueError):
        read_layers(p, "0" * 64)
    base = np.ones((8, 10, 3), dtype="f")
    whole = insert(base, pin, 42, planes, manifest)
    assert np.array_equal(whole[3:7, 2:8, 0], layers["Beauty.R"])
    assert whole[2, 2, 0] == 1 and whole[7, 2, 0] == 1 and np.all(base == 1)
    with pytest.raises(ValueError):
        insert(base, pin, 43, planes, manifest)
    with pytest.raises(ValueError):
        insert(base, "0" * 64, 42, planes, manifest)
    planes["Depth.Z"][0, 0] = 50
    with pytest.raises(ValueError):
        insert(base, pin, 42, planes, manifest)


def test_reject_bad_pass(tmp_path, layers):
    import numpy as np

    d = layers["Depth.Z"]
    for changes in (
        {"Gap.R": d},
        {"Normal.Z": d[:1]},
        {"Depth.Z": d.astype("f2")},
        {"Depth.Z": -d},
        {"QC.Negative": d},
        {"Beauty.R": np.full_like(d, np.nan)},
        {"Motion.X": d},
    ):
        with pytest.raises(ValueError):
            write_layers(
                tmp_path / "bad.exr",
                [6, 4],
                [0, 0, 6, 4],
                1,
                "f" * 64,
                layers | changes,
            )
    assert not (tmp_path / "bad.exr").exists()


def test_window_tampering(tmp_path, layers):
    import OpenEXR as exr

    p = tmp_path / "frame.exr"
    changed = tmp_path / "changed.exr"
    write_layers(p, [10, 8], [2, 3, 6, 4], 42, "f" * 64, layers)
    with exr.File(str(p), separate_channels=True, num_threads=1) as f:
        f.header()["dataWindow"] = ((1, 2), (6, 5))
        f.write(str(changed))
    with pytest.raises(ValueError, match="图层、帧号或窗口"):
        read_layers(changed)


def test_prequantisation_masks_and_cli(tmp_path, layers):
    import numpy as np

    pytest.importorskip("PyOpenColorIO")
    if not os.environ.get("CFG"):
        pytest.skip("set CFG to installed OCIO config")
    cfg = Path(os.environ["CFG"])
    a = np.array(
        [[[0.5, 0, 0, 0.5], [-1, 4, 3, 0], [0.75, 0.75, 0.75, 0.5]]], dtype="f"
    )
    before = a.copy()
    planes, stats = diagnose(a, cfg, saturation=2)
    assert stats["visible_pixels"] == 2
    assert stats["diagnostics"]["QC.Negative"]["new"] == 1
    assert stats["diagnostics"]["QC.AboveOne"]["before"] == 1
    assert planes["QC.Negative"][0, 1] == 0 and np.array_equal(a, before)
    source = tmp_path / "source.exr"
    store_linear(source, a, 7, "a" * 64)
    out = tmp_path / "out"
    doc = package(source, sha(source), out, [1, 0, 2, 1], cfg)
    assert doc["signed_off"] is False and len(doc["planes"]) == 9
    with pytest.raises(ValueError):
        package(source, "f" * 64, tmp_path / "fail", [1, 0, 2, 1], cfg)
