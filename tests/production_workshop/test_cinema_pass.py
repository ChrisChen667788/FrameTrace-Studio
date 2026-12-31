import json
import os
from pathlib import Path

import pytest
from PIL import Image

from tools import cinema_pass as cp


@pytest.mark.parametrize("shot,n", [("wet", 72), ("drum", 48), ("rotor", 48)])
def test_take(shot, n):
    draft = cp.plan(shot, "preview", "CPU")
    assert draft["selected"] == [1, n // 2, n]
    assert cp.plan(shot, "still", "METAL")["width"] == 3840
    movie = cp.plan(shot, "movie", "CPU")
    assert movie["width"] == 1920 and movie["selected"] == list(range(1, n + 1))
    assert cp.controls(draft["controls"])


@pytest.mark.parametrize(
    "kw",
    [
        {"width": 2000},
        {"samples": False},
        {"width": -1},
        {"samples": 129},
        {"samples": 0},
    ],
)
def test_budget(kw):
    with pytest.raises(ValueError):
        cp.plan("wet", "movie", "CPU", **kw)


def test_no_external_wet(tmp_path):
    with pytest.raises(ValueError):
        cp.source_scene("wet", tmp_path)
    with pytest.raises(ValueError):
        cp.source_scene("rotor", None)
    assert cp.source_scene("wet", None) == (None, None)


def test_source_proof(tmp_path):
    f = tmp_path / "scene.blend"
    f.write_bytes(b"mock-only")
    proof = tmp_path / "reopened.json"
    cfg = tmp_path / "task.json"
    cp.save(cfg, {"shot": "mill", "draft": False})
    cp.save(
        proof,
        {"shot": "mill", "scene": cp.digest(f), "external_paths": 0, "frames": 96},
    )
    cp.save(tmp_path / "scene.json", {"scene": cp.digest(f), "task": cp.digest(cfg)})
    assert cp.source_scene("drum", tmp_path) == (f, cp.digest(f))
    with pytest.raises(ValueError):
        cp.source_scene("rotor", tmp_path)
    cfg.write_text('{"shot":"mill","draft":false,"change":true}')
    with pytest.raises(ValueError):
        cp.source_scene("drum", tmp_path)
    f.write_bytes(b"other")
    with pytest.raises(ValueError):
        cp.source_scene("drum", tmp_path)


def test_relative_bounds():
    controls = cp.BASE | {"roughness": -0.063, "ev": 0.45, "distance": 1.085}
    revision = {
        "decision": "revise",
        "controls": cp.BASE | {"roughness": -0.035, "ev": 0.2, "distance": 1.07},
    }
    assert cp.offset(controls, revision) == cp.BASE | {
        "roughness": -0.07,
        "ev": 0.5,
        "distance": 1.12,
    }
    assert cp.offset(controls, None) is None
    assert cp.offset(controls, {"decision": "inspect"}) is None


@pytest.mark.parametrize("guard,expected", [([], 2), (["intersection_review"], 1)])
def test_no_recursion_or_overwrite(monkeypatch, tmp_path, guard, expected):
    attempts = []

    def mock_render(dest, task, *args):
        attempts.append(task)
        dest.mkdir()
        cp.save(dest / "cinema-check.json", {"rotor": {"inspect": guard}})
        return [dest / "a.png"]

    def mock_review(*args, **kwargs):
        return {"proposal": {"decision": "revise", "controls": cp.BASE | {"ev": 0.1}}}

    monkeypatch.setattr(cp, "render", mock_render)
    monkeypatch.setattr(cp, "review", mock_review)
    monkeypatch.setattr(cp, "source_scene", lambda *a: (None, None))
    output = tmp_path / "take"
    task = cp.plan("rotor", "still", "METAL")
    r = cp.produce(output, task, ollama="local", retry=True)
    assert len(attempts) == expected
    assert r["selected"] == "original" and r["human_review"]
    assert (r["revision"] is None) == bool(guard)
    with pytest.raises(FileExistsError):
        cp.produce(output, task)
    assert len(attempts) == expected


def test_retry_no_movie_or_replay(tmp_path):
    for mode, opts in [
        ("movie", {"ollama": "local"}),
        ("preview", {}),
        ("preview", {"replay": tmp_path}),
    ]:
        with pytest.raises(ValueError):
            cp.produce(
                tmp_path / "new", cp.plan("wet", mode, "CPU"), retry=True, **opts
            )
        assert not (tmp_path / "new").exists()


@pytest.mark.parametrize(
    "opts",
    [{"ollama": "remote-cloud"}, {"ollama": "a", "replay": "b"}, {"replay": "missing"}],
)
def test_invalid_review_route_does_not_start_render(tmp_path, monkeypatch, opts):
    monkeypatch.setattr(cp, "make_cache", lambda *a: pytest.fail("started simulation"))
    output = tmp_path / "new"
    with pytest.raises(ValueError):
        cp.produce(output, cp.plan("wet", "movie", "CPU"), **opts)
    assert not output.exists()


def test_existing_dangling_destination_is_not_followed(tmp_path, monkeypatch):
    output = tmp_path / "shortcut"
    target = tmp_path / "untouched"
    output.symlink_to(target)
    monkeypatch.setattr(cp, "make_cache", lambda *a: pytest.fail("started simulation"))
    with pytest.raises(FileExistsError):
        cp.produce(output, cp.plan("wet", "movie", "CPU"))
    assert not target.exists()


def test_small_cut(tmp_path):
    paths = []
    for i in range(8):
        path = tmp_path / f"{i}.png"
        Image.new("RGB", (320, 180), (30 * i, 100, 180)).save(path)
        paths.append(path)
    movie = tmp_path / "test.mp4"
    result = cp.encode(paths, movie, cuts=(5,))
    assert result["frames"] == 8 and result["max_mae"] < 6
    with pytest.raises(ValueError):
        cp.encode(paths, movie)


@pytest.mark.skipif(
    not os.getenv("FT_CINEMA_ROTOR"), reason="opt-in trusted local rotor shot"
)
def test_blender_challenges(tmp_path):
    source = Path(os.environ["FT_CINEMA_ROTOR"]).resolve()
    assert source.is_file() and not source.is_symlink()
    script = tmp_path / "challenge.py"
    script.write_text("""
import bpy, sys, json, os
sys.path.insert(0,os.getcwd())
from tools.blender_cinema_challenge import inject
from tools.blender_rotor_guard import inspect_rotor
data={}
for case in ("control","geometry","composition","material"):
    bpy.ops.wm.open_mainfile(filepath=sys.argv[-2],load_ui=False,use_scripts=False)
    sc=bpy.context.scene
    sc.frame_set(24)
    inject(sc,case)
    data[case]=inspect_rotor(sc,[24])
with open(sys.argv[-1],'x') as f: json.dump(data,f)
""")
    result = tmp_path / "result.json"
    cp.run_local(
        [
            "blender",
            "-b",
            "--factory-startup",
            "-Y",
            "--python-exit-code",
            "1",
            "-P",
            script,
            "--",
            source,
            result,
        ],
        tmp_path,
        "native.log",
    )
    d = json.loads(result.read_bytes())
    assert not d["control"]["inspect"]
    assert "intersection_review" in d["geometry"]["inspect"]
    assert "framing_or_focus_review" in d["composition"]["inspect"]
    assert "material_review" in d["material"]["inspect"]


@pytest.mark.skipif(
    os.getenv("FT_BLENDER_SCENE_TEST") != "1", reason="optional native subframe test"
)
def test_crossing_pi_survives_shutter(tmp_path):
    """A seam spin hides between beautiful keyframes. Detect it before rendering."""
    script = tmp_path / "spin.py"
    script.write_text("""
import sys,bpy,os,json
sys.path.insert(0,os.getcwd())
from tools.blender_cinema import camera
from tools.blender_cinema_check import shutter_arc
s=bpy.context.scene
s.frame_start=1
s.frame_end=48
camera(s,"drum",dict(distance=1.05,focus=1))
good=shutter_arc(s)
poses=[]
for f in range(1,49):
    s.frame_set(f)
    poses.append(s.camera.rotation_euler.to_quaternion())
s.camera.animation_data_clear()
for f,q in enumerate(poses,1):
    s.camera.rotation_euler=q.to_euler()
    s.camera.keyframe_insert("rotation_euler",frame=f)
bad=shutter_arc(s)
with open(sys.argv[-1],'x') as handle:
    json.dump([good,bad],handle)
""")
    report = tmp_path / "subframes.json"
    cp.run_local(
        [
            "blender",
            "-b",
            "--factory-startup",
            "-Y",
            "--python-exit-code",
            "1",
            "-P",
            script,
            "--",
            report,
        ],
        tmp_path,
        "check.log",
    )
    good, bad = json.loads(report.read_bytes())
    assert good < 0.01 and bad > 1


def _png(frame, width, tone):
    size = width, width * 9 // 16
    image = Image.new("RGB", size, (22, tone, 134))
    image.paste((220, 120, 70), (0, 0, width // 2, size[1]))
    image.save(frame, compress_level=1)


def test_take_rejects_swaps_and_missing_proof(tmp_path):
    from tools.cinema_desk import take

    n = cp.FRAMES["rotor"]
    task = cp.plan("rotor", "movie", "CPU")
    scene = tmp_path / "scene.blend"
    scene.write_bytes(b"Dummy")
    cp.save(tmp_path / "task.json", task)
    proof = {
        "shot": "rotor",
        "width": 1920,
        "frames": n,
        "scene": cp.digest(scene),
        "task": cp.digest(tmp_path / "task.json"),
        "peak_quarter_frame_rad": 0.003,
    }
    cp.save(tmp_path / "cinema-check.json", proof)
    view = tmp_path / "frames"
    view.mkdir()
    seq = []
    for i in range(1, n + 1):
        frame = view / f"{i:04d}.png"
        _png(frame, 1920, 70 + i)
        seq.append(frame)
    cp.save(
        tmp_path / "vision.json", cp.review("rotor", [seq[0], seq[n // 2 - 1], seq[-1]])
    )
    manifest = tmp_path / "manifest.json"
    with pytest.raises(ValueError):
        take(tmp_path, "rotor")
    cp.save(
        manifest,
        {"scene": cp.digest(scene), "frames": [{"sha256": cp.digest(f)} for f in seq]},
    )
    assert len(take(tmp_path, "rotor")[0]) == n
    seq[8].write_bytes(seq[7].read_bytes())
    with pytest.raises(ValueError):
        take(tmp_path, "rotor")
    _png(seq[8], 640, 90)
    changed = json.loads(manifest.read_bytes())
    changed["frames"][8]["sha256"] = cp.digest(seq[8])
    manifest.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="尺寸"):
        take(tmp_path, "rotor")
    proof["peak_quarter_frame_rad"] = 1
    (tmp_path / "cinema-check.json").write_text(json.dumps(proof))
    with pytest.raises(ValueError, match="快门"):
        take(tmp_path, "rotor")


def test_previous_frame_bound_to_verified_master(tmp_path):
    from tools.cinema_desk import previous_frame

    folder = tmp_path / "rotor" / "master"
    image = folder / "frames" / "0049.png"
    image.parent.mkdir(parents=True)
    _png(image, 1280, 60)
    cp.save(folder / "reopened.json", {"scene": "one", "shot": "turbine"})
    cp.save(folder / "verified.json", {"scene": "one", "clip": "movie"})
    cp.save(
        folder / "clip.json",
        {"sha256": "movie", "samples": [{"sha256": cp.digest(image)}] * 96},
    )
    assert previous_frame(tmp_path, "rotor", "one") == image
    with pytest.raises(ValueError, match="母版"):
        previous_frame(tmp_path, "rotor", "other")
    _png(image, 1280, 124)
    with pytest.raises(ValueError, match="母版"):
        previous_frame(tmp_path, "rotor", "one")


@pytest.mark.parametrize("name", ["rotor", "wet"])
def test_hero_requires_matching_project_and_source(tmp_path, name):
    from tools.cinema_desk import hero

    dest = tmp_path / "out"
    dest.mkdir()
    folder = tmp_path / name
    count = cp.FRAMES[name]
    image = folder / "frames" / f"{count // 2:04d}.png"
    image.parent.mkdir(parents=True)
    _png(image, 3840, 80)
    scene = folder / "scene.blend"
    scene.write_bytes(b"still")
    cp.save(folder / "task.json", cp.plan(name, "still", "CPU"))
    proof = {
        "shot": name,
        "width": 3840,
        "frames": count,
        "scene": cp.digest(scene),
        "task": cp.digest(folder / "task.json"),
    }
    cache = {"frames": [1, 2]}
    source = None if name == "wet" else "original"
    if name == "wet":
        cp.save(folder / "cache.json", cache)
        proof["cache"] = cp.digest(folder / "cache.json")
    cp.save(folder / "cinema-check.json", proof)
    cp.save(
        folder / "manifest.json",
        {
            "source": source,
            "scene": cp.digest(scene),
            "frames": [{"sha256": cp.digest(image)}],
        },
    )
    with pytest.raises(ValueError, match="来源"):
        hero(tmp_path, name, dest, "wrong")
    if name == "wet":
        with pytest.raises(ValueError, match="湿磨"):
            hero(tmp_path, name, dest, source, {"frames": [2, 1]})
    assert not (dest / "hero.png").exists()
    assert hero(tmp_path, name, dest, source, cache) == f"{name}/hero.png"
    assert cp.digest(dest / "hero.png") == cp.digest(image)
    scene.write_bytes(b"replaced")
    with pytest.raises(ValueError, match="工程"):
        hero(tmp_path, name, dest, source, cache)
