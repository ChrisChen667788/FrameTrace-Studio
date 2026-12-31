import itertools
import json
import math
import os
from copy import deepcopy
from pathlib import Path

import pytest
from PIL import Image

from frametrace.assembly_direction import N, cubic, parse, poses, prompt, standard
from tools.direct_assembly import prepare
from tools.render_assembly import build, checked, validate_image
from tools.review_scene_trials import package
from tools.verify_assembly import same_shot


@pytest.mark.parametrize("kind", ["mill", "turbine"])
def test_director_roundtrip(kind, tmp_path, monkeypatch):
    from frametrace import scene_provider

    draft, base, replay, live = [
        tmp_path / x for x in ("draft", "base", "replay", "live")
    ]
    assert not prepare(draft, kind)["validated"]
    with pytest.raises(ValueError):
        checked(draft)
    monkeypatch.setenv("FT_MILL_BLEND", "/secret/project.blend")
    monkeypatch.setenv("FT_TURBINE_BLEND", "/secret/second.blend")
    passed = []

    def call(text, **kwargs):
        passed.append(text)
        return {"status": 200}, json.dumps(standard(kind))

    monkeypatch.setattr(scene_provider, "generate", call)
    a = prepare(base, kind, fixed=True)
    b = prepare(replay, kind, replay=base / "direction.json")
    assert not passed
    c = prepare(live, kind, live=True, profile="model")
    assert passed == [prompt(kind)] and "secret" not in passed[0]
    assert a["direction_sha256"] == b["direction_sha256"] == c["direction_sha256"]
    assert checked(live)[0] == kind and checked(live) == checked(replay)
    with pytest.raises(FileExistsError):
        prepare(live, kind, live=True, profile="model")
    assert len(passed) == 1
    (base / "prompt.txt").write_text("other")
    with pytest.raises(ValueError):
        checked(base)
    (replay / "direction.json").write_text("{}")
    with pytest.raises(ValueError):
        checked(replay)


@pytest.mark.parametrize(
    "opts",
    [
        {"live": True},
        {"live": True, "profile": "m", "config": "test"},
        {"replay": "demo", "fixed": True},
        {"profile": "m"},
        {"live": True, "fixed": True, "profile": "m"},
    ],
)
def test_ambiguous_provider(tmp_path, opts):
    with pytest.raises(ValueError):
        prepare(tmp_path / "dir", "mill", **opts)
    assert not (tmp_path / "dir").exists()


def test_model_failure_no_success_or_fallback(tmp_path, monkeypatch):
    from frametrace import scene_provider

    monkeypatch.setattr(
        scene_provider, "generate", lambda *a, **kw: ({"status": 403}, None)
    )
    with pytest.raises(ValueError):
        prepare(tmp_path / "blocked", "mill", live=True, profile="model")
    assert not json.loads((tmp_path / "blocked" / "run.json").read_bytes())["validated"]
    assert not (tmp_path / "blocked" / "direction.json").exists()


@pytest.mark.parametrize(
    "area,key,value",
    [
        ("surface", "grain", True),
        ("surface", "wear", 0.99),
        ("surface", "polished_rough", float("nan")),
        ("hall", "window", "file://source"),
        ("hall", "floor", "#xyz123"),
        ("hall", "ambient", 1),
        ("lights", 1, [59, 30, 1.7, 1, 1, "#EEEEEE"]),
        ("lights", 3, [0, 1, 2]),
        ("move", 1, [0.1, 54, 0]),
        ("move", 2, [0.5, 51, 0]),
        ("move", 3, [1, 50, -1]),
    ],
)
def test_reject_unbounded_art(area, key, value):
    data = standard("mill")
    data[area][key] = value
    with pytest.raises(ValueError):
        parse(json.dumps(data))


def test_model_cannot_drive_geometry_or_speed():
    for k in ["rpm", "rail", "bpy", "import", "part", "camera", "output"]:
        with pytest.raises(ValueError):
            parse(json.dumps(standard("mill") | {k: "anything"}))
    for raw in ["{}", None, "x" * 16888, '{"intent":1,"intent":2}', "[]", "import bpy"]:
        with pytest.raises(ValueError):
            parse(raw)


@pytest.mark.parametrize(
    "kind,drive", [("mill", False), ("mill", True), ("turbine", False)]
)
def test_continuous_rail(kind, drive):
    plan = standard(kind)
    path = poses(kind, plan, drive=drive)
    assert len(path) == N
    assert all(
        r["frame"] == j
        and r["distance"] > 1
        and abs(math.dist(r["position"], r["target"]) - r["distance"]) < 1e-8
        for j, r in enumerate(path, 1)
    )
    assert all(
        0 < math.dist(a["position"], b["position"]) < 0.6
        and abs(a["lens"] - b["lens"]) < 0.3
        for a, b in itertools.pairwise(path)
    )
    with pytest.raises(ValueError):
        poses("turbine", plan, drive=True)
    assert cubic(plan["move"], 0) == plan["move"][0]
    assert cubic(plan["move"], 1) == plan["move"][-1]


def test_render_rejects_unsafe_sources(tmp_path):
    source = tmp_path / "untrusted.blend"
    source.write_text("not read")
    link = tmp_path / "link.blend"
    link.symlink_to(source)
    plan = tmp_path / "plan"
    prepare(plan, "turbine", fixed=True)
    for src, opts in [
        (link, {}),
        (source, {"drive": True}),
        (source, {"device": "bad"}),
        (source, {"film_samples": 0}),
    ]:
        with pytest.raises(ValueError):
            build(plan, src, tmp_path / "render", **opts)
    assert not (tmp_path / "render").exists()


def test_exposure_limits(tmp_path):
    img = tmp_path / "frame.png"
    Image.new("RGB", (640, 360), "black").save(img)
    with pytest.raises(ValueError):
        validate_image(img, 640)
    with pytest.raises(ValueError):
        validate_image(img, 1280)


def test_matched_reference_checks_motion():
    a = {
        "settings": {"kind": "mill", "reference": False},
        "motion": [1, 2],
        "rig": {"rpm": 4},
        "blender": "demo",
    }
    b = deepcopy(a)
    b["settings"]["reference"] = True
    same_shot(a, b)
    for key in ("motion", "rig", "blender"):
        with pytest.raises(ValueError):
            same_shot(a, b | {key: None})
    b["settings"]["drive"] = True
    with pytest.raises(ValueError):
        same_shot(a, b)


def test_assembly_anonymous_sets(tmp_path):
    import hashlib

    def source(name, drive=False):
        folder = tmp_path / name
        folder.mkdir()
        report = {
            "step": "mill",
            "settings": {
                "kind": "mill",
                "source_sha256": "fixture",
                "device": "CPU",
                "samples": 8,
                "width": 640,
                "drive": drive,
            },
            "hashes": {"source": "fixture"},
            "stills": {},
        }
        for shot in ("start", "end", "hero"):
            f = folder / (shot + ".png")
            Image.new("RGB", (32, 18), "gray").save(f)
            report["stills"][shot] = {
                "sha256": hashlib.sha256(f.read_bytes()).hexdigest()
            }
        (folder / "quality.json").write_text(json.dumps(report))
        return folder

    a, b, c = source("one"), source("two"), source("drive", True)
    assert package(tmp_path / "ok", [a, b]).is_file()
    with pytest.raises(ValueError):
        package(tmp_path / "no", [a, c])


@pytest.mark.parametrize("kind", ["mill", "turbine"])
def test_opt_in_trusted_source(tmp_path, kind):
    if os.getenv("FT_ASSEMBLY_SMOKE") != "1":
        pytest.skip("private source required")
    source = Path(os.environ["FT_" + kind.upper() + "_BLEND"])
    plan = tmp_path / "plan"
    prepare(plan, kind, fixed=True)
    result = build(plan, source, tmp_path / "out", width=640, samples=2)
    assert result["step"] == kind and len(result["stills"]) == 3
    assert json.loads((tmp_path / "out" / "check.json").read_bytes())["frames"] == 96


@pytest.mark.parametrize("kind", ["mill", "turbine"])
def test_reject_mixed_or_incomplete_samples(tmp_path, monkeypatch, kind):
    from tools import verify_assembly as v

    scene = {
        "settings": {"kind": kind, "source_sha256": "input", "motion": False},
        "blend_sha256": "test",
    }
    check = {"blend_sha256": "test", "camera": {}, "rotors": []}
    monkeypatch.setattr(v, "validate", lambda folder: (scene, {}, check))
    samples = [{"frame": i / 2 + 1, "overlapping_faces": 0} for i in range(2 * N - 1)]
    obj = {
        "source_blend_sha256": "test",
        "samples": samples,
        "clear_at_samples": True,
        "comparison": "gear_pair" if kind == "mill" else "shaft_vs_fixed",
        "stationary_meshes": 1,
        "blade_sweep_candidates": 0,
    }

    def run(**patch):
        (tmp_path / "contacts.json").write_text(json.dumps(obj | patch))
        return v.verify(tmp_path)

    assert run()["contact_samples"] == 191
    for wrong in [
        {"samples": samples[:-1]},
        {"samples": samples[:-1] + [samples[0]]},
        {"samples": samples[:-1] + [dict(samples[-1], overlapping_faces=1)]},
        {"comparison": "wrong"},
        {"source_blend_sha256": "wrong"},
        {"clear_at_samples": False},
    ]:
        with pytest.raises(ValueError):
            run(**wrong)
    if kind == "turbine":
        with pytest.raises(ValueError):
            run(blade_sweep_candidates=1)
        with pytest.raises(ValueError):
            run(stationary_meshes=0)


def test_encoded_frame_changes_rejected(tmp_path, monkeypatch):
    from tools import verify_assembly as v
    from tools.render_scene import digest

    dest = tmp_path / "film.mp4"
    dest.write_bytes(b"fixture")
    (tmp_path / "frames").mkdir()
    first = tmp_path / "frames" / "0001.png"
    Image.new("RGB", (160, 90), "black").save(first)
    video = {
        "fps": 24,
        "frames": N,
        "width": 1280,
        "height": 720,
        "samples": [{"sha256": digest(first)}] * N,
        "sha256": digest(dest),
    }
    monkeypatch.setattr(v, "probe", lambda *_: None)
    monkeypatch.setattr(
        v.subprocess, "check_output", lambda *a, **k: b"\xff" * (N * 160 * 90 * 3)
    )
    with pytest.raises(ValueError, match="第 1 帧"):
        v.compare_encoded(tmp_path, video)
    first.write_bytes(b"other")
    with pytest.raises(ValueError, match="0001.png"):
        v.compare_encoded(tmp_path, video)
    dest.write_bytes(b"changed")
    with pytest.raises(ValueError, match="film.mp4"):
        v.compare_encoded(tmp_path, video)
