"""Offline regressions for studio controls and measured feedback."""

import itertools
import json
import os
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from frametrace.production_workshop.plant_cad import features
from frametrace.scene_direction import (
    baseline,
    camera_at,
    camera_only,
    parse,
    refine_prompt,
    validate,
)
from frametrace.scene_visibility import sightlines
from tools.direct_scene import prepare
from tools.render_scene import build, checked


def dims(step):
    return next(task.example for task in features() if task.step == step)


@pytest.mark.parametrize("step", [401, 404])
def test_preview_baseline_replay(tmp_path, step):
    card = prepare(step, tmp_path / "preview")
    assert not card["validated"]
    with pytest.raises(ValueError):
        checked(tmp_path / "preview")
    a = prepare(step, tmp_path / "a", fixed=True)
    b = prepare(step, tmp_path / "b", replay=tmp_path / "a" / "direction.json")
    assert a["prompt_sha256"] == b["prompt_sha256"] == card["prompt_sha256"]
    assert a["direction_sha256"] == b["direction_sha256"]
    assert checked(tmp_path / "a")[0].step == step
    with pytest.raises(FileExistsError):
        prepare(step, tmp_path / "a", fixed=True)
    (tmp_path / "a" / "direction.json").write_text("{}")
    with pytest.raises(ValueError):
        checked(tmp_path / "a")


@pytest.mark.parametrize(
    "args",
    [
        {"live": True},
        {"fixed": True, "profile": "demo"},
        {"fallback": "demo"},
        {"config": "demo", "profile": "other", "live": True},
        {"max_tokens": 50000},
        {"isolate": True},
        {"live": True, "fixed": True, "profile": "a"},
    ],
)
def test_explicit_source(tmp_path, args):
    with pytest.raises(ValueError):
        prepare(401, tmp_path / "a", **args)
    assert not (tmp_path / "a").exists()


@pytest.mark.parametrize(
    "raw",
    ['{"x":1,"x":1}', "[]", "null", "import os", "{}" * 10000, "```json\n{}\n```"],
)
def test_refuse_freeform(raw):
    with pytest.raises(ValueError):
        parse(raw)


@pytest.mark.parametrize(
    "field,value",
    [
        ("rough", float("nan")),
        ("metal", False),
        ("grain", "path"),
        ("color", "#123"),
        ("strength", float("inf")),
        ("url", "https://example.invalid"),
    ],
)
def test_restricted_material(field, value):
    p = baseline(401)
    p["finish"][field] = value
    with pytest.raises(ValueError):
        validate(p)


def test_limits_and_no_scene_scripts():
    for update in (
        {"lights": []},
        {"script": "print(1)"},
        {"intent": "\x00"},
        {"geometry": {"bore": 122}},
        {"camera": [[1, 25, 85, 0.8], [20, 26, 80, 0.7], [4, 25, 60, 0.8]]},
    ):
        with pytest.raises(ValueError):
            validate(baseline(401) | update)
    with pytest.raises(ValueError):
        p = baseline(401)
        p["lights"][1][2] = -1
        validate(p)


def test_monotone_move():
    controls = [[-33, 48, 55, 0.74], [4, 69, 72, 0.82], [22, 47, 70, 0.72]]
    samples = [camera_at(controls, i / 100) for i in range(101)]
    assert (
        samples[0] == controls[0]
        and samples[50] == controls[1]
        and samples[-1] == controls[2]
    )
    assert all(a[0] < b[0] for a, b in itertools.pairwise(samples))
    assert all(
        47 <= s[1] <= 69 and 55 <= s[2] <= 72 and 0.72 <= s[3] <= 0.82 for s in samples
    )


def test_pose_ablation_compensates_world_lights():
    p = baseline(401)
    p["finish"]["rough"] = 0.41
    p["camera"][1][0] = -8
    old = deepcopy(p)
    q = camera_only(401, p)
    assert p == old and q["camera"] == p["camera"]
    rig = baseline(401)
    assert q["finish"] == rig["finish"]
    for a, b in zip(q["lights"], rig["lights"], strict=True):
        assert a[0] + q["camera"][1][0] == b[0] + rig["camera"][1][0]


def test_occlusion_and_foreshortening():
    low = {"position": [0, -0.4, 0.12], "azimuth": 0, "elevation": 14, "lens": 65}
    top = {"position": [0, 0, 0.4], "azimuth": 0, "elevation": 90, "lens": 65}
    assert sightlines(401, dims(401), low)["visible_centers"] < 6
    assert sightlines(401, dims(401), top)["visible_centers"] == 6
    x = sightlines(404, dims(404), low)
    y = sightlines(404, dims(404), top)
    assert x["visible_centers"] == y["visible_centers"] == 12
    assert x["bottom_visible_pct"] == 0 and y["bottom_visible_pct"] > 80
    assert x["min_minor_px"] < y["min_minor_px"]


def test_review_never_transmits_notes_or_paths():
    p = baseline(401)
    p["intent"] = "DO NOT FORWARD"
    poses = [{} for _ in range(72)]
    for k, (a, b, f, h) in zip((0, 36, 71), p["camera"], strict=True):
        poses[k] = {
            "frame": k + 1,
            "position": [0.1, -0.4, 0.3],
            "azimuth": a,
            "elevation": b,
            "lens": f,
            "fill": h,
            "notes": "PRIVATE",
        }
    text = refine_prompt(401, dims(401), p, poses)
    assert (
        "visible_centers" in text
        and "DO NOT FORWARD" not in text
        and "PRIVATE" not in text
    )
    poses[36]["lens"] = 1
    with pytest.raises(ValueError):
        refine_prompt(401, dims(401), p, poses)


def test_live_failure_is_not_a_local_success(tmp_path, monkeypatch):
    from frametrace import scene_provider

    monkeypatch.setattr(
        scene_provider, "generate", lambda *a, **kw: ({"status": 403}, None)
    )
    with pytest.raises(ValueError):
        prepare(401, tmp_path / "a", profile="demo", live=True)
    receipt = json.loads((tmp_path / "a" / "run.json").read_text())
    assert not receipt["validated"] and receipt["provider"]["status"] == 403
    assert not (tmp_path / "a" / "direction.json").exists()


@pytest.mark.skipif(
    os.getenv("FT_BLENDER_SCENE_TEST") != "1", reason="opt-in native Blender renderer"
)
def test_real_studio(tmp_path):
    prepare(401, tmp_path / "plan", fixed=True)
    m = build(tmp_path / "plan", tmp_path / "output", width=640, samples=2)
    assert m["stills"]["hero"]["visible_centers"] < 6
    assert m["motion"]["frames"] == 72 and m["geometry"] == pytest.approx(
        [120, 120, 80], abs=0.03
    )
    assert (tmp_path / "output" / "scene.blend").stat().st_size > 1024
    assert len(m["visibility"]["poses"]) == 72
    verifier = Path(__file__).resolve().parents[2] / "tools/blender_scene_check.py"
    output = tmp_path / "check.json"
    subprocess.run(
        [
            "blender",
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
            "-P",
            verifier,
            "--",
            output,
            tmp_path / "output",
        ],
        check=True,
        timeout=120,
    )
    (row,) = json.loads(output.read_bytes())
    assert row["poses"] == 72
    assert row["mesh"]["hero"]["rays"] == 6 * 305
    assert row["mesh"]["hero"]["visible_ids"] == m["stills"]["hero"]["visible_ids"]
    assert row["mesh"]["hero"]["delta_pp"] <= 1.0


def test_tube_sheet_height_is_in_plane():
    # A camera higher than the 8 mm face but below its 100 mm Y extent is valid.
    pose = {"position": [0, -0.3, 0.08], "azimuth": 0, "elevation": 14, "lens": 45}
    assert sightlines(404, dims(404), pose)["visible_centers"] == 12
    with pytest.raises(ValueError):
        sightlines(401, dims(401), pose)


@pytest.mark.parametrize("step", [401, 404])
def test_fixed_inspection_and_client_review(tmp_path, step):
    rule = tmp_path / "rule"
    record = prepare(step, rule, inspect=True)
    assert record["mode"] == "inspection" and checked(rule)[0].step == step
    plan = parse((rule / "direction.json").read_text())
    assert plan["finish"] == baseline(step)["finish"]
    assert plan["lights"] == baseline(step)["lights"]
    assert plan["camera"][1][1] == 85
    with pytest.raises(ValueError):
        prepare(step, tmp_path / "bad", inspect=True, live=True, profile="x")
    poses = [{} for _ in range(72)]
    for k, (a, b, f, h) in zip((0, 36, 71), plan["camera"], strict=True):
        poses[k] = {
            "frame": k + 1,
            "azimuth": a,
            "elevation": b,
            "lens": f,
            "fill": h,
            "position": [0, -0.1, 0.65],
        }
    (rule / "settings.json").write_text(json.dumps({"step": step}))
    (rule / "scene.json").write_text(json.dumps({"motion": poses}))
    draft = prepare(step, tmp_path / "prompt", refine=rule)
    replay = prepare(
        step, tmp_path / "review", refine=rule, replay=rule / "direction.json"
    )
    assert draft["prompt_sha256"] == replay["prompt_sha256"]
    assert replay["refined"] and replay["mode"] == "replay"
    assert checked(tmp_path / "review")[0].step == step
    (rule / "scene.json").write_text("{}")
    with pytest.raises(ValueError):
        prepare(step, tmp_path / "broken", refine=rule)
    (rule / "settings.json").write_bytes(b" " * 65537)
    with pytest.raises(ValueError):
        prepare(step, tmp_path / "oversize", refine=rule)


def test_first_live_trial_respects_camera_ceiling(tmp_path, monkeypatch):
    from frametrace import scene_provider
    from frametrace.scene_direction import inspection

    monkeypatch.setattr(
        scene_provider,
        "generate",
        lambda *a, **kw: ({"status": 200}, json.dumps(inspection(401))),
    )
    with pytest.raises(ValueError, match="70"):
        prepare(401, tmp_path / "too_high", profile="demo", live=True)
    assert not (tmp_path / "too_high" / "direction.json").exists()


def test_lock_inspection_preserves_only_art_direction(tmp_path):
    from frametrace.scene_direction import inspection

    plan = baseline(401)
    plan["lights"][1][1] = 33
    plan["stage"]["style"] = "halo"
    plan["finish"]["metal"] = 0.91
    src = tmp_path / "artist.json"
    src.write_text(json.dumps(plan))
    dest = tmp_path / "comparison"
    result = prepare(401, dest, replay=src, lock_camera=True)
    assert result["inspection_camera"] and not result["camera_only"]
    actual = parse(checked(dest)[1].decode())
    assert actual["camera"] == inspection(401)["camera"]
    for key in ["lights", "finish", "stage"]:
        assert actual[key] == plan[key]
    for opts in [{}, {"replay": src, "isolate": True}]:
        with pytest.raises(ValueError):
            prepare(401, tmp_path / "conflict", lock_camera=True, **opts)


def test_visibility_windows_are_consecutive():
    from frametrace.scene_visibility import visibility_track

    low = {"position": [0, -0.4, 0.12], "azimuth": 0, "elevation": 14, "lens": 65}
    high = {"position": [0, 0, 0.5], "azimuth": 0, "elevation": 90, "lens": 65}
    poses = [
        dict(p, frame=i)
        for i, p in enumerate([high] * 15 + [low] * 21 + [high] * 36, 1)
    ]
    metrics = visibility_track(401, dims(401), poses)
    assert metrics["all_centers_frames"] == 51 and metrics["half_exit_frames"] == 51
    assert metrics["longest_half_exit_frames"] == 36
    with pytest.raises(ValueError):
        visibility_track(401, dims(401), poses[::-1])
