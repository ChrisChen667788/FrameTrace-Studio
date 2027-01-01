"""Offline contract tests. Fixture frames do not count as Cycles renders."""

import functools
import operator
import shutil

import pytest
from PIL import Image, PngImagePlugin

from frametrace import cg_render as cr
from frametrace.fusion import CUTS, sha
from tools.cg_bake import fit
from tools.cg_conform import cycles_movie, facts
from tools.cg_queue import report


@pytest.fixture
def files(tmp_path):
    a = tmp_path / "work/preview"
    a.mkdir(parents=True)
    (tmp_path / "physics").mkdir()
    (tmp_path / "review").mkdir()
    for p in (
        "physics/input.json",
        "work/preview/frames.json",
        "work/湿磨装配-材质细化.blend",
    ):
        (tmp_path / p).write_text("[]")
    return tmp_path


def job(root):
    scene = root / "work/湿磨装配-材质细化.blend"
    return cr.recipe(scene, root, sha(scene), "check", 1, 4, 2)


@pytest.mark.parametrize(
    "span",
    [(0, 1, 1), (2, 1, 1), (1, 2, 25), (1, 1441, 12), (True, 2, 1), (1, 4, False)],
)
def test_bad_range(span):
    with pytest.raises(ValueError):
        list(cr.batches(*span))


def test_cuts():
    assert list(cr.batches(238, 245, 4)) == [
        [238, 239, 240],
        [241, 242, 243, 244],
        [245],
    ]
    assert functools.reduce(operator.iadd, list(cr.batches(1, 1440, 11)), []) == list(
        range(1, 1441)
    )
    assert all(
        len({cr.moment(x)[0] for x in span}) == 1 for span in cr.batches(1, 1440, 13)
    )


def test_estimate():
    p = cr.estimate(1440, 3840, [60, 160, 197])
    assert p["remaining_seconds"] == 230400 and p["reserve_bytes"] == 4 * 1024**3
    for v in ([], [float("nan")], [0], [-1]):
        with pytest.raises(ValueError):
            cr.estimate(1, 3840, v)


def test_source_lock(files):
    cfg = job(files)
    assert cfg == job(files)
    for name in ("work/preview/frames.json", "physics/input.json"):
        (files / name).write_text("modified")
        assert cfg["job"] != job(files)["job"]
        (files / name).write_text("[]")
    with pytest.raises(ValueError):
        cr.recipe(files / "work/湿磨装配-材质细化.blend", files, "bad", "uhd")
    with pytest.raises(ValueError):
        fit(files, files, files / "bad")
    assert not (files / "bad").exists()


def test_lock_and_reserve(files):
    with cr.exclusive(files), pytest.raises(RuntimeError), cr.exclusive(files):
        pass
    with pytest.raises(OSError):
        cr.guard(files, 10**24, files.stat().st_dev)
    with pytest.raises(OSError):
        cr.guard(files, 0, files.stat().st_dev + 1)
    p = files / "a"
    p.symlink_to(files / "work")
    with pytest.raises(OSError):
        cr.guard(p, 0, files.stat().st_dev)
    with pytest.raises(ValueError):
        cr.read(p)


def frame(folder, idx, cfg, wrong=None):
    file = folder / f"{idx:04}.png"
    meta = PngImagePlugin.PngInfo()
    for k, v in {
        "Frame": str(idx),
        "Camera": "floor",
        "cycles.ViewLayer.samples": "4",
    }.items():
        meta.add_text(k, "8" if k == wrong else v)
    im = Image.new("RGB", (960, 540), (38 * idx, 30, 18))
    if wrong != "blank":
        im.paste((236, 208, 140), (20, 20, 640, 430))
    im.save(file, pnginfo=meta)
    cr.write(
        file.with_suffix(".json"),
        {
            "frame": idx,
            "camera": "floor",
            "width": 960,
            "spp_limit": 4,
            "engine": "CYCLES",
            "seconds": 1,
            "sha256": sha(file),
            "job": cfg["job"],
        },
    )


@pytest.mark.parametrize(
    "fault", ["Frame", "Camera", "cycles.ViewLayer.samples", "blank"]
)
def test_metadata(files, fault):
    cfg = job(files)
    frame(files, 1, cfg, fault)
    with pytest.raises(ValueError):
        cr.frame_record(files, 1, cfg)


def test_broken_image(files):
    cfg = job(files)
    frame(files, 1, cfg)
    assert cr.frame_record(files, 1, cfg)["luma"] > 0
    (files / "0001.png").write_bytes(b"broken")
    with pytest.raises(ValueError):
        cr.frame_record(files, 1, cfg)
    for numbers in ([1, 1], [2, 1], [1, 2]):
        with pytest.raises(ValueError):
            cr.checked([{"frame": n, "pixel": "same"} for n in numbers], [1, 2])


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="needs ffmpeg"
)
def test_checkpoint(files, monkeypatch):
    cfg = job(files)
    out = files / "job"
    scene = files / "work/湿磨装配-材质细化.blend"
    seen = []

    def driver(scene, blender, cfg, dest, frames):
        s = dest / "staging"
        s.mkdir(exist_ok=True)
        for n in frames:
            if (s / f"{n:04}.json").exists():
                continue
            frame(s, n, cfg)
            seen.append(n)
            if n == 1:
                (dest / "PAUSE").touch()
                break

    monkeypatch.setattr(cr, "render_segment", driver)
    cr.run(out, scene, None, cfg, False)
    assert report(out)["in_staging"] == 1
    assert report(out)["state"] == "paused"
    with pytest.raises(ValueError):
        cr.concat(out, cfg)
    with pytest.raises(ValueError):
        cr.run(out, scene, None, {**cfg, "width": 3840}, False, True)
    assert (out / "PAUSE").exists()
    (out / "0001-0002.mp4").write_bytes(b"unfinished")
    cr.run(out, scene, None, cfg, False, True)
    assert report(out)["sealed"] == 4 and not report(out)["signed_off"]
    assert list(out.glob("*.unverified-*.mp4"))
    assert cr.inspect_video(out / "assembly.mp4", 960, 4)["decoded"] == 4
    with pytest.raises(ValueError):
        cycles_movie(files, out)
    with pytest.raises(ValueError):
        cr.inspect_video(out / "assembly.mp4", 960, 3)
    cr.run(out, scene, None, cfg, False, True)
    assert seen == [1, 2, 3, 4]
    for i in (1, 2):
        frame(files, 5 - i, cfg)
    with pytest.raises(ValueError):
        cr.decoded_error(out / "0001-0002.mp4", files, [3, 4])
    (out / "0001-0002.mp4").write_bytes(b"changed")
    with pytest.raises(ValueError):
        report(out)


def test_conform_gate(files):
    source = files / "physics/input.json"
    cr.write(
        source,
        {
            "schema": "frametrace.cg-fluid.v1",
            "events": [{}],
            "stats": {"broken": 1, "remaining": 71, "fragments": 12},
        },
    )
    ref = files / "review/references.json"
    cr.write(ref, {"input": sha(source), "broken": 1, "fragments": 12})
    qc = files / "review/fusion-qc.json"
    base = {
        "status": "clear",
        "passed": True,
        "issues": [],
        "cuts": list(CUTS),
        "summary": {"depth_frames": 1440, "frames": 1440},
    }
    cr.write(qc, base)
    assert facts(files) == [1, 12]
    for change in (
        {"issues": [1]},
        {"passed": False},
        {"cuts": [1]},
        {"status": "blocked"},
    ):
        cr.write(qc, base | change)
        with pytest.raises(ValueError):
            facts(files)
    cr.write(qc, base)
    cr.write(ref, {"input": sha(source), "broken": 39, "fragments": 21})
    with pytest.raises(ValueError):
        facts(files)


def test_native_lease(files):
    import subprocess
    import sys

    with cr.exclusive(files):
        cmd = [
            sys.executable,
            "-c",
            "import fcntl,sys; fcntl.flock(open(sys.argv[1],'a+b'),fcntl.LOCK_EX|fcntl.LOCK_NB)",
            str(files / "run.lock"),
        ]
        assert cr.run_child(cmd, capture_output=True).returncode != 0
        index = cr._lock_fds.get()[0]
        cr.run_child([sys.executable, "-c", f"import os;os.fstat({index})"], check=True)
    assert subprocess.run(cmd, check=False).returncode == 0


def test_conform_recovery(files):
    from tools.cg_conform import recover

    meta = files / "test.json"
    movie = files / "test.mp4"
    stage = files / ("test." + "0" * 32 + ".partial.mp4")
    stage.write_bytes(b"staged")
    rec = {
        "sha256": sha(stage),
        "source": "a",
        "renderer": "cycles",
        "signed_off": False,
    }
    for name in ("../outside.mp4", "bad.mp4", None):
        cr.write(meta, rec | {"staging": name})
        with pytest.raises(ValueError):
            recover(movie, meta, {"source": "a"}, "cycles")
    cr.write(meta, rec | {"staging": stage.name})
    with pytest.raises(ValueError):
        recover(movie, meta, {"source": "a"}, "metal")
    assert recover(movie, meta, {"source": "a"}, "cycles") == rec
    assert movie.is_file() and not stage.exists()
    assert recover(movie, meta, {"source": "a"}, "cycles") == rec
    movie.write_bytes(b"bad")
    with pytest.raises(ValueError):
        recover(movie, meta, {"source": "a"}, "cycles")


def test_timeout_then_check(files, monkeypatch):
    import subprocess

    attempts = []

    def slow():
        attempts.append(1)
        if len(attempts) < 3:
            raise subprocess.TimeoutExpired("diskutil", 5)
        return files

    monkeypatch.setattr(cr, "storage_root", slow)
    monkeypatch.setattr(cr.time, "sleep", lambda _: None)
    assert cr.checked_volume() == files
    assert len(attempts) == 3

    def unmounted():
        attempts.append(1)
        raise ValueError("unmounted")

    monkeypatch.setattr(cr, "storage_root", unmounted)
    with pytest.raises(ValueError):
        cr.checked_volume()
    assert len(attempts) == 4
