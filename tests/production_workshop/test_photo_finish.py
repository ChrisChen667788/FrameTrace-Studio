import hashlib
import json

import pytest
from PIL import Image, ImageCms

from frametrace.photo_finish import PhotoError, calibrate
from tools.calibrate_finish import run


def source(path, image=None, **kwargs):
    if image is None:
        image = Image.new("RGB", (32, 32), "#707070")
    image.save(path, **kwargs)
    return {
        "file": path.name,
        "source": "field-photo",
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "regions": {"coat": [0, 0, 1, 1]},
    }


def test_local_only_hash_and_no_overwrite(tmp_path):
    row = source(tmp_path / "private-frame.png")
    src = tmp_path / "manifest.json"
    dst = tmp_path / "out.json"
    src.write_text(json.dumps([row]))
    fitted = run(src, dst)
    assert json.loads(dst.read_text()) == calibrate([row], tmp_path) == fitted
    assert "private-frame" not in dst.read_text()
    assert fitted["materials"]["coat"] == {
        "srgb": "#707070",
        "wear": 0,
        "variation": 0,
        "views": 1,
        "tint_linear": [1, 1, 1],
    }
    before = dst.read_bytes()
    with pytest.raises(PhotoError):
        run(src, dst)
    assert before == dst.read_bytes()
    (tmp_path / row["file"]).write_bytes(b"changed")
    with pytest.raises(PhotoError, match="摘要"):
        calibrate([row], tmp_path)


def test_mpo_reads_primary_only(tmp_path):
    photo = Image.new("RGB", (64, 64), "#843010")
    aux = Image.new("RGB", (32, 32), "#112233")
    row = source(
        tmp_path / "photo.jpg", photo, format="MPO", save_all=True, append_images=[aux]
    )
    result = calibrate([row], tmp_path)
    evidence = result["evidence"][0]
    assert (
        evidence["display_size"] == [64, 64]
        and evidence["image_selection"] == "mpo-primary"
    )
    assert evidence["regions"]["coat"]["rgb"][0] > 125
    assert all(0.18 <= v <= 2.5 for v in result["materials"]["coat"]["tint_linear"])


def test_orientation_and_embedded_profile(tmp_path):
    image = Image.new("RGB", (32, 64), "#202020")
    image.paste("#BCBCBC", (0, 32, 32, 64))
    tags = Image.Exif()
    tags[274] = 6
    tags[272] = "sensitive-camera"
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    row = source(tmp_path / "oriented.png", image, exif=tags, icc_profile=icc)
    row["regions"] = {"coat": [0, 0, 0.5, 1]}
    result = calibrate([row], tmp_path)
    report = result["evidence"][0]
    assert report["display_size"] == [64, 32] and report["color"] == "icc-to-srgb"
    assert result["materials"]["coat"]["srgb"] == "#BCBCBC"
    assert "sensitive-camera" not in json.dumps(report)


def test_variation_and_equal_photo_weight(tmp_path):
    patterned = Image.new("RGB", (120, 120), "#A0A0A0")
    for i in range(0, 120, 4):
        patterned.paste("#323232", (i, 0, i + 1, 120))
    a = source(tmp_path / "first.png", patterned)
    b = source(tmp_path / "second.png")
    out = calibrate([a, b], tmp_path)
    coat = out["materials"]["coat"]
    assert coat["views"] == 2 and coat["srgb"] == "#888888"
    assert 0 < coat["wear"] < 0.5 and 0 < coat["variation"] <= 0.35
    with pytest.raises(PhotoError, match="重复"):
        calibrate([a, a], tmp_path)


@pytest.mark.parametrize(
    "roi",
    [
        [0, 1, 1, 0],
        [0, 0, 0.1, 0.1],
        [-0.3, 0, 0.5, 0.5],
        [True, 0, 1, 1],
        [float("nan"), 0, 1, 1],
        None,
    ],
)
def test_reject_invalid_roi(tmp_path, roi):
    row = source(tmp_path / "test.png")
    row["regions"] = {"drum": roi}
    with pytest.raises(PhotoError, match="取样框"):
        calibrate([row], tmp_path)


@pytest.mark.parametrize("color", ["black", "white"])
def test_unusable_exposure(tmp_path, color):
    row = source(tmp_path / "mono.png", Image.new("RGB", (64, 64), color))
    with pytest.raises(PhotoError, match="剪切"):
        calibrate([row], tmp_path)


def test_partial_alpha_and_unknown_sources(tmp_path):
    row = source(tmp_path / "alpha.png", Image.new("RGBA", (64, 64), "#ffeeaa70"))
    with pytest.raises(PhotoError, match="不透明"):
        calibrate([row], tmp_path)
    with pytest.raises(PhotoError, match="来源"):
        calibrate([row | {"source": "synthetic"}], tmp_path)
    with pytest.raises(PhotoError, match="材质标识"):
        calibrate([row | {"regions": {"../x": [0, 0, 1, 1]}}], tmp_path)


def test_no_duplicate_keys_or_symlinks(tmp_path):
    row = source(tmp_path / "original.png")
    (tmp_path / "alias.png").symlink_to(tmp_path / "original.png")
    with pytest.raises(PhotoError, match="普通文件"):
        calibrate([row | {"file": "alias.png"}], tmp_path)
    src = tmp_path / "manifest.json"
    src.write_text('[{"file":"one", "file":"two"}]')
    with pytest.raises(PhotoError, match="重复字段"):
        run(src, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_ambiguous_color(tmp_path):
    image = Image.new("RGB", (75, 64), "red")
    image.paste("lime", (25, 0, 50, 64))
    image.paste("blue", (50, 0, 75, 64))
    row = source(tmp_path / "bands.png", image)
    with pytest.raises(PhotoError, match="单一颜色"):
        calibrate([row], tmp_path)
