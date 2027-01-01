from pathlib import Path

import pytest
from PIL import Image

from frametrace.fusion import sha
from tools import cg_local_field as lf


def test_local_hash_and_links(tmp_path):
    data = tmp_path / "a"
    data.write_bytes(b"a")
    pin = {"file": str(data), "sha256": sha(data)}
    assert lf.checked(pin) == data
    link = tmp_path / "bad"
    link.symlink_to(data)
    with pytest.raises(ValueError):
        lf.checked(pin | {"file": str(link)})
    data.write_bytes(b"b")
    with pytest.raises(ValueError):
        lf.checked(pin)


def test_nominal_does_not_imply_working():
    site = {
        "working_diameter_mm": None,
        "scope": "design_only",
        "nominal_length_mm": 6100,
        "nominal_diameter_mm": 4570,
    }
    job = {"job": "a", "blend": "x"}
    model = {
        "driver_job": "a",
        "sha256": "x",
        "scope": "model_only",
        "independent_acceptance": False,
        "mesh_vertices": 2824,
        "speed_label_rpm": 3.5,
        "axial_m": [-3.05, 3.05],
        "radial_m": [2.22, 2.285],
        "nominal_length_m": 6.10,
        "nominal_diameter_m": 4.57,
    }
    rec = lf.compare_geometry(job, model, site)
    assert (
        rec["matches_rounded_mm"]
        and rec["working_diameter_mm"] is None
        and rec["measured_rpm"] is None
    )
    conflict = lf.compare_geometry(job, model, site | {"nominal_length_mm": 6200})
    assert not conflict["matches_rounded_mm"]
    for patch in (
        {"driver_job": "q"},
        {"sha256": "w"},
        {"independent_acceptance": True},
        {"speed_label_rpm": float("nan")},
        {"nominal_diameter_m": 4},
        {"scope": "field"},
    ):
        with pytest.raises(ValueError):
            lf.compare_geometry(job, model | patch, site)


@pytest.mark.parametrize("f", [True, 0, 1441, 1.2])
def test_invalid_frame(f):
    with pytest.raises(ValueError):
        lf.frame_binding(Path("."), {}, {"frame": f})


def test_bound_frame(monkeypatch):
    plan = {"ranges": [[238, 240], [241, 243]]}
    src = {"frame": 241, "clip": "b"}

    def get(queue, config, frames):
        assert frames == [241, 242, 243]
        return {"clip": {"sha256": "b"}}

    monkeypatch.setattr(lf, "receipt", get)
    lf.frame_binding(Path("."), plan, src)
    for data in (src | {"frame": 255}, src | {"clip": "c"}):
        with pytest.raises(ValueError):
            lf.frame_binding(Path("."), plan, data)
    with pytest.raises(ValueError):
        lf.frame_binding(Path("."), {"ranges": [[238, 241], [241, 243]]}, src)


def test_rgb_only(tmp_path):
    pytest.importorskip("cv2")
    image = tmp_path / "test.png"
    Image.new("RGB", (96, 96), (140, 128, 110)).save(image)
    info = lf.observed(image, [[0, 0, 48, 48]])
    assert info["median_red_minus_blue"] == 30
    assert info["regions"][0]["roughness"] is None
    assert info["regions"][0]["metallic"] is None
    for boxes in ([[-1, 5, 60, 60]], [[1, 5, 111, 60]], [[1, 5, 12, 60]]):
        with pytest.raises(ValueError):
            lf.observed(image, boxes)
