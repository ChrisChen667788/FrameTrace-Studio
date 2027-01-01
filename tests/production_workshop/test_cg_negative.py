"""CPU-only EXR and OCIO tests using numeric fixtures, never launching the renderer."""

import json
import os
import sys
from pathlib import Path

import pytest

from frametrace import cg_negative as neg
from frametrace.cg_render import RESERVE, digest, read, write
from frametrace.fusion import LENGTH, NAMES, moment, sha
from tools import cg_archive as archive
from tools import cg_grade as grading

SRC = "a" * 64


@pytest.fixture
def pixels():
    np = pytest.importorskip("numpy")
    # Premultiplied linear data. Two transparent pixels, one fractional alpha,
    # negative values, highlights, a fractional value not representable as half.
    a = np.array(
        [
            [[-0.22, 2.5, 0.1234567, 1.0], [0.1, 0.25, 0.375, 0.5]],
            [[0, 0, 0, 0], [0, 0, 0, 0]],
        ],
        dtype=np.float32,
    )
    return np, a


@pytest.fixture
def exr():
    return pytest.importorskip("OpenEXR", minversion="3.5")


@pytest.fixture
def config():
    pytest.importorskip("PyOpenColorIO")
    path = os.environ.get("CFG")
    if not path:
        pytest.skip("set CFG to an installed compatible OCIO config")
    assert Path(path).is_file()
    return Path(path)


def test_budget():
    size = neg.budget(3840, 2160, LENGTH, 0)
    assert size["raw_bytes"] == 3840 * 2160 * 16 * LENGTH
    assert not size["capacity_ok"] and size["max_frames"] == 0
    required = size["required_free_bytes"]
    assert required > RESERVE + size["raw_bytes"]
    assert neg.budget(3840, 2160, LENGTH, required)["capacity_ok"]
    assert neg.budget(3840, 2160, LENGTH, required - 1)["max_frames"] == LENGTH - 1
    for invalid in (
        (-1, 256, 1, 0),
        (64, 64, True, 0),
        (64, 64, LENGTH + 1, 0),
        (64, 64, 1, 1, 8),
    ):
        with pytest.raises(ValueError):
            neg.budget(*invalid)


def test_plan(tmp_path):
    p = tmp_path / "work/湿磨装配-材质细化.blend"
    for f in (
        p,
        tmp_path / "physics/input.json",
        tmp_path / "work/preview/frames.json",
    ):
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_text("{}")

    expected_hash = sha(p)

    def run(
        expected=expected_hash, first=1, last=2, width=320, samples=16, denoise=False
    ):
        return archive.plan(
            tmp_path,
            tmp_path / "out",
            expected,
            first,
            last,
            width,
            samples,
            0,
            denoise,
        )

    job, counts = run()
    assert job["height"] == 180 and job["width"] == 320 and not job["denoise"]
    assert job["id"] == digest({k: v for k, v in job.items() if k != "id"})
    assert counts["two_copies_bytes"] == 2 * counts["required_free_bytes"] - RESERVE
    assert len({job["id"], run(denoise=True)[0]["id"], run(samples=17)[0]["id"]}) == 3
    for bad in (
        {"expected": SRC},
        {"first": 2, "last": 1},
        {"width": 777},
        {"samples": True},
        {"samples": 513},
    ):
        with pytest.raises(ValueError):
            run(**bad)


def test_reject_pixels(pixels):
    np, x = pixels
    for y in (x.astype("f2"), x.astype("f8"), x[:, :, :2], x[0], x[:0]):
        with pytest.raises(ValueError):
            neg.fill(y)
    for idx, v in ((0, np.nan), (2, np.inf), (3, -0.1), (3, 1.2)):
        y = x.copy()
        y[0, 0, idx] = v
        with pytest.raises(ValueError):
            neg.fill(y)
    assert neg.fill(x[:, ::-1]).flags.c_contiguous


@pytest.mark.parametrize("mode", ["ZIP", "PIZ"])
@pytest.mark.parametrize("channels", [3, 4])
def test_full_float_exr(tmp_path, pixels, exr, mode, channels):
    np, x = pixels
    # Use more than one compression block; random inputs require all 32 bits.
    rng = np.random.default_rng(622)
    values = np.tile(x, (32, 27, 1))
    values[:, :, 0] += rng.random(values.shape[:2], dtype="f") * 0.02
    values[:, :, 0] *= values[:, :, 3]
    values = values[:, :, :channels]
    dst = tmp_path / "a.exr"
    doc = neg.store_linear(dst, values, 12, SRC, mode)
    y, h = neg.open_linear(dst)
    assert y.dtype == np.float32 and np.array_equal(y.view("u4"), values.view("u4"))
    assert h["compression"] == getattr(exr, f"{mode}_COMPRESSION")
    assert h["ftPixels"] == neg.hash_pixels(values) == doc["pixel"]
    assert (
        h["ftAssociation"] == "premultiplied"
        and h["ftSource"] == SRC
        and doc["sha256"] == sha(dst)
    )
    assert y.min() < 0 and y.max() > 1
    with pytest.raises(ValueError):
        neg.store_linear(dst, x, 12, SRC)
    assert sha(dst) == doc["sha256"] and not list(tmp_path.glob(".*.exr"))


def test_bad_files(tmp_path, exr, pixels):
    _, x = pixels
    dst = tmp_path / "test.exr"
    for frame, source, mode in [
        (1, SRC, "DWAA"),
        (0, SRC, "ZIP"),
        (True, SRC, "ZIP"),
        (5, "bad", "ZIP"),
    ]:
        with pytest.raises(ValueError):
            neg.store_linear(dst, x, frame, source, mode)
    with exr.File({}, {"RGBA": x}) as f:
        f.write(str(dst))
    with pytest.raises(ValueError):
        neg.open_linear(dst)
    with exr.File({"compression": exr.PXR24_COMPRESSION}, {"RGBA": x}) as f:
        f.write(str(dst))
    with pytest.raises(ValueError):
        neg.open_linear(dst, tagged=False)
    with exr.File(
        {
            "ftSpace": neg.SPACE,
            "ftSchema": neg.MAGIC,
            "ftPixels": SRC,
            "ftAssociation": "premultiplied",
            "ftFrame": 1,
            "ftSource": SRC,
        },
        {"RGBA": x},
    ) as f:
        f.write(str(dst))
    with pytest.raises(ValueError):
        neg.open_linear(dst)
    with exr.File([exr.Part({}, {"RGBA": x}, name) for name in ("beauty", "aux")]) as f:
        f.write(str(dst))
    with pytest.raises(ValueError):
        neg.open_linear(dst, tagged=False)
    link = tmp_path / "link.exr"
    link.symlink_to(dst)
    with pytest.raises(ValueError):
        neg.open_linear(link, tagged=False)


def test_sequence(tmp_path, exr, pixels):
    _, x = pixels
    neg.store_linear(tmp_path / "0001.exr", x, 1, SRC)
    neg.store_linear(tmp_path / "0002.exr", x, 2, SRC, "PIZ")
    info = neg.check_sequence(tmp_path, 1, 2, SRC)
    assert [a["repeat"] for a in info["frames"]] == [False, True] and not info[
        "signed_off"
    ]
    for first, last, source in (
        (1, 1, "b" * 64),
        (2, 1, SRC),
        (0, 1, SRC),
        (True, 1, SRC),
    ):
        with pytest.raises(ValueError):
            neg.check_sequence(tmp_path, first, last, source)
    neg.store_linear(tmp_path / "0003.exr", x, 4, SRC)
    neg.store_linear(tmp_path / "0004.exr", x[:1], 4, SRC)
    neg.store_linear(tmp_path / "0005.exr", x, 5, SRC)
    for first, last in [(2, 3), (4, 5)]:
        with pytest.raises(ValueError):
            neg.check_sequence(tmp_path, first, last, SRC)


def test_grade_controls(pixels):
    np, x = pixels
    original = x.copy()
    assert np.array_equal(neg.grade(x), x)
    y = neg.grade(x, ev=1, gains=(1, 2, 0.5))
    assert np.allclose(y[0, 0], [-0.44, 10, 0.1234567, 1])
    assert np.array_equal(y[..., 3], x[..., 3])
    assert np.allclose(neg.grade(x, contrast=2)[0, 1], [0.11, 0.41, 0.66, 0.5])
    mono = neg.grade(x, saturation=0)
    assert np.allclose(mono[..., 0], mono[..., 1]) and np.allclose(
        mono[..., 2], mono[..., 1]
    )
    assert np.array_equal(original, x)
    for bad in (
        {"ev": True},
        {"ev": 11},
        {"saturation": 4},
        {"contrast": 0},
        {"gains": [1, 2]},
        {"gains": [np.nan, 1, 1]},
    ):
        with pytest.raises(ValueError):
            neg.grade(x, **bad)


def test_scopes(pixels):
    np, x = pixels
    info = neg.scopes(x)
    assert (
        info["visible_pixels"] == 2
        and info["negative_pct"] == info["over_one_pct"] == 50
    )
    assert info["rgb_min"] == pytest.approx([-0.22, 0.5, 0.1234567])
    assert info["rgb_max"] == pytest.approx([0.2, 2.5, 0.75])
    assert info["luma_p01_p50_p99"] == sorted(info["luma_p01_p50_p99"])
    with pytest.raises(ValueError):
        neg.scopes(np.zeros_like(x))


@pytest.mark.parametrize("look", ["AgX", "Standard", "ACES 2.0"])
def test_ocio(pixels, config, look):
    np, x = pixels
    original = x.copy()
    preview, meta = neg.view_pixels(x, config, view=look)
    assert (
        meta["processor"]
        and meta["config_sha256"] == sha(config)
        and meta["view"] == look
    )
    assert (
        preview.shape == (2, 2, 3)
        and preview.dtype == np.uint8
        and np.array_equal(x, original)
    )
    expected, _ = neg.view_pixels(
        np.array([[[0.2, 0.5, 0.75]]], dtype="f"), config, view=look
    )
    assert np.array_equal(expected[0, 0], preview[0, 1])
    assert np.array_equal(preview[1, 0], preview[1, 1])
    if look == "Standard":
        assert preview[0, 0, 0] == 0 and preview[0, 0, 1] == 255
        assert np.allclose(preview[0, 1], [124, 188, 225], atol=1)
    with pytest.raises(ValueError):
        neg.view_pixels(x, config, view="unknown")
    with pytest.raises(ValueError):
        neg.view_pixels(x, config, display="none")


def test_look_command(tmp_path, monkeypatch, config, pixels, exr, capsys):
    _, x = pixels
    source = tmp_path / "source.exr"
    dest = tmp_path / "proof"
    original = neg.store_linear(source, x, 1, SRC)
    monkeypatch.setattr(grading, "checked_volume", lambda: None)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "cg_grade",
            "look",
            str(source),
            "--config",
            str(config),
            "--dest",
            str(dest),
            "--ev",
            "-1",
            "--gains",
            "1",
            "1",
            "1",
        ],
    )
    grading.main()
    out = json.loads(capsys.readouterr().out)
    assert out == read(dest / "look.json") and not out["signed_off"]
    assert out["source"] == sha(source) == original["sha256"]
    assert out["output"] == sha(dest / "monitor.png")
    assert out["before"]["rgb_max"][1] == 2.5 and out["after"]["rgb_max"][1] == 1.25
    with pytest.raises(FileExistsError):
        grading.main()
    different = neg.proof_strip(source, config, tmp_path / "alt", {"ev": 1})
    assert (
        different["look_id"] != out["look_id"] and different["output"] != out["output"]
    )
    monkeypatch.setattr(grading, "checked_volume", lambda: tmp_path)
    with pytest.raises(SystemExit):
        grading.main()
    assert (
        sha(source) == original["sha256"] and sha(dest / "monitor.png") == out["output"]
    )


@pytest.fixture
def native(tmp_path, pixels, exr):
    """Small deterministic native-like file. This is not Blender render evidence."""
    np, x = pixels
    folder = tmp_path / "trial"
    base = folder / "native"
    base.mkdir(parents=True)
    source = base / "0001.exr"
    job = {
        "first": 1,
        "last": 1,
        "width": 320,
        "height": 180,
        "samples": 4,
        "denoise": False,
    }
    job["id"] = digest(job)
    camera = NAMES[moment(1)[0]]
    pixels = np.tile(x, (90, 160, 1))
    with exr.File(
        {
            "colorInteropID": "lin_rec709_scene",
            "Frame": "1",
            "Camera": "Camera " + camera,
            "cycles.ViewLayer.samples": "4",
            "compression": exr.ZIP_COMPRESSION,
        },
        {"RGBA": pixels},
    ) as f:
        f.write(str(source))
    receipt = {
        "engine": "CYCLES",
        "device": "CPU",
        "camera": camera,
        "frame": 1,
        "samples": 4,
        "job": job["id"],
        "native": sha(source),
    }
    write(source.with_suffix(".json"), receipt)
    write(base / "input.json", job)
    return folder, job


def test_archive_import(native, monkeypatch, capsys):
    folder, job = native
    index = archive.import_native(folder / "native", folder / "archive", job)
    assert not index["signed_off"] and index["shape"] == [180, 320, 4]
    assert index == grading.verify(folder)["sequence"]
    dest = folder / "stats"
    dest.mkdir()
    monkeypatch.setattr(grading, "checked_volume", lambda: None)
    monkeypatch.setattr(
        sys, "argv", ["cg_grade", "verify", str(folder), "--dest", str(dest)]
    )
    grading.main()
    stats = read(dest / "summary.json")
    assert json.loads(capsys.readouterr().out) == stats["metrics"]
    assert stats["trials"][0]["scopes"][0]["visible_pixels"] == 320 * 90
    assert not stats["signed_off"] and stats["pending"]
    with pytest.raises(FileExistsError):
        archive.import_native(folder / "native", folder / "archive", job)


def test_import_reject_wrong_source(native):
    folder, job = native
    base = folder / "native"
    receipt = base / "0001.json"
    original = read(receipt)
    for key, value in (
        ("camera", "other"),
        ("samples", 10),
        ("device", "GPU"),
        ("engine", "EEVEE"),
        ("job", SRC),
        ("frame", 2),
        ("native", SRC),
    ):
        write(receipt, original | {key: value})
        with pytest.raises(ValueError):
            archive.import_native(base, folder / ("bad-" + key), job)
        assert not (folder / ("bad-" + key) / "index.json").exists()
    # Make the sidecar match a different sampling request. The EXR must still reject it.
    write(receipt, original | {"samples": 8})
    with pytest.raises(ValueError):
        archive.import_native(base, folder / "wrong", job | {"samples": 8})
    write(receipt, original)
    with pytest.raises(ValueError):
        archive.import_native(base, folder / "width", job | {"width": 640})


def test_archive_tamper(native):
    folder, job = native
    archive.import_native(folder / "native", folder / "archive", job)
    for path, key, value in [
        ("native/input.json", "width", 1),
        ("archive/index.json", "source", SRC),
        ("archive/records.json", "pixel", SRC),
        ("native/0001.json", "native", SRC),
        ("native/0001.json", "samples", 99),
        ("native/0001.json", "engine", "EEVEE"),
        ("native/0001.json", "device", "GPU"),
        ("native/0001.json", "camera", "other"),
        ("archive/records.json", "bytes", 100),
        ("archive/records.json", "size", [1, 1, 4]),
    ]:
        path = folder / path
        original = read(path)
        changed = (
            [original[0] | {key: value}]
            if isinstance(original, list)
            else original | {key: value}
        )
        write(path, changed)
        with pytest.raises(ValueError):
            grading.verify(folder)
        write(path, original)
    assert grading.verify(folder)["samples"] == 4


def test_window_boundaries(pixels):
    np, _ = pixels
    good = (np.array([0, 0]), np.array([11, 6]))
    assert neg.window({"dataWindow": good, "displayWindow": good}) == (12, 7)
    for box in (([0, 1], [11, 6]), ([0, 0], [8192, 6]), ([0, 0], [-1, 6])):
        with pytest.raises(ValueError):
            neg.window({"dataWindow": box, "displayWindow": box})
    with pytest.raises(ValueError):
        neg.window({"dataWindow": good, "displayWindow": ([0, 0], [10, 6])})


def test_native_reject_nonfloat_and_extra_passes(tmp_path, pixels, exr):
    np, x = pixels
    target = tmp_path / "native.exr"
    for channels in (
        {"RGBA": x.astype(np.float16)},
        {"RGBA": x, "depth": np.ones(x.shape[:2], dtype=np.float32)},
    ):
        with exr.File({}, channels) as f:
            f.write(str(target))
        with pytest.raises(ValueError):
            neg.open_linear(target, tagged=False)


def test_atomic_conflict(tmp_path, pixels, exr, monkeypatch):
    _, x = pixels
    destination = tmp_path / "source.exr"
    old = neg.open_linear

    def race(path, *args, **kw):
        result = old(path, *args, **kw)
        # Simulate a second writer taking the path after original validation.
        destination.write_bytes(b"untouched")
        return result

    monkeypatch.setattr(neg, "open_linear", race)
    with pytest.raises(FileExistsError):
        neg.store_linear(destination, x, 4, SRC)
    assert destination.read_bytes() == b"untouched"
    assert list(tmp_path.iterdir()) == [destination]


def test_archive_plan_cli(tmp_path, monkeypatch, capsys):
    project = tmp_path / "projects" / "example"
    dest = tmp_path / "render" / "trial"
    dest.parent.mkdir()
    original = project / "work/湿磨装配-材质细化.blend"
    for p in (
        original,
        project / "physics/input.json",
        project / "work/preview/frames.json",
    ):
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_text("{}")
    monkeypatch.setattr(archive, "checked_volume", lambda: tmp_path)

    def forbid(*args, **kwargs):
        pytest.fail("plan must never invoke the renderer")

    monkeypatch.setattr(archive.subprocess, "run", forbid)
    args = [
        "cg_archive",
        "plan",
        str(project),
        str(dest),
        "--expected",
        sha(original),
        "--first",
        "2",
        "--last",
        "4",
        "--width",
        "320",
    ]
    monkeypatch.setattr(sys, "argv", args)
    archive.main()
    details = json.loads(capsys.readouterr().out)
    assert details["raw_bytes"] == 3 * 320 * 180 * 16
    assert not dest.exists()
    args[3] = str(tmp_path / "wrong")
    with pytest.raises(SystemExit):
        archive.main()
    assert not (tmp_path / "wrong").exists()


@pytest.mark.parametrize("display", ["Display P3", "Rec.1886"])
def test_alternate_display(pixels, config, display):
    np, x = pixels
    original = neg.hash_pixels(x)
    output, details = neg.view_pixels(x, config, display=display, view="AgX")
    assert details["display"] == display and details["view"] == "AgX"
    assert details["alpha"] == "straight" and 0 <= details["outside_pct"] <= 100
    assert output.dtype == np.uint8 and original == neg.hash_pixels(x)
