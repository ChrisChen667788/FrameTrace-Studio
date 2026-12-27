"""Independent, synthetic acceptance probes for the sixteen pending roadmap tickets.

No shared workspace, cloud services, network or Unreal. Set FT_INDEPENDENT86_OUT
to retain anonymized evidence in a dedicated directory when running this module.
"""

import csv
import hashlib
import json
import os
import shutil
import subprocess
import zipfile
from copy import deepcopy
from pathlib import Path

import pytest
from PIL import Image, ImageChops

from frametrace import changes8, layers8
from frametrace.projects import extract
from frametrace.store import Stale
from frametrace.studio_ops import (
    n019,
    n021,
    n022,
    n023,
    n024,
    n025,
    n029,
    n030,
    n031,
    n032,
    n033,
    n034,
    n035,
    n036,
    n037,
    n038,
    n039,
    n041,
    n044,
    x211,
)
from frametrace.workbench import checked, execute


def evidence(ticket, report, *files):
    folder = os.getenv("FT_INDEPENDENT86_OUT")
    if not folder:
        return
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    artifacts = {}
    for source in files:
        target = out / (ticket + "-" + source.name)
        shutil.copyfile(source, target)
        artifacts[target.name] = hashlib.sha256(target.read_bytes()).hexdigest()
    (out / f"{ticket}.json").write_text(
        json.dumps(
            {"synthetic": True, "observations": report, "artifacts_sha256": artifacts},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf8",
    )


@pytest.fixture
def flow(dbctx):
    """Run the production workbench over a disposable, isolated SQLite store."""
    ctx = dbctx
    records = {}
    ctx.latest = lambda key: (
        deepcopy(records[key]["result"]) if key in records else None
    )
    ctx.file = lambda key, name: checked(ctx.store, records[key], name)

    def run(op, **params):
        key = op.__name__.split(".")[-1]
        inputs = deepcopy(params)
        files = {}
        if "video" in inputs:
            files["video"] = (inputs.pop("video_name"), inputs.pop("video"))
        record = execute(ctx.store, ctx.pid, ctx.v, key, inputs, files, {key: op})
        records[key] = record
        ctx.out = ctx.store.root / ctx.pid / "studio" / record["rid"]
        return deepcopy(record["result"]["data"])

    return run


def test_T009_object_scope_expiry_and_replay(dbctx, monkeypatch):
    store = dbctx.store
    original = extract("独立工况", ["低速行程。切换至回位。"])
    pid, other = store.create(original), store.create(original)
    edit = original.model_copy(deep=True)
    edit.shots[1].wpm = 233
    t = 1900000000
    monkeypatch.setattr(changes8.time, "time", lambda: t)
    proposal = changes8.issue(store, pid, 1, edit)
    assert proposal["changes"] == [
        {"field": "/shots/S02/wpm", "before": 195, "after": 233}
    ]
    assert proposal["until"] == t + 300

    def accept(q, project=pid, revision=1):
        return changes8.finish(store, project, revision, q["token"], "accept")

    with pytest.raises(Stale):
        accept(proposal, other)
    with pytest.raises(Stale):
        accept(proposal, revision=2)
    t += 300
    with pytest.raises(Stale):
        accept(proposal)
    bad = changes8.issue(store, pid, 1, edit)
    with store.tx() as db:
        db.execute(
            "update proposal8 set body=replace(body,'233','234') where status='open'"
        )
    with pytest.raises(ValueError, match="内容变化"):
        accept(bad)
    assert store.read(pid) == (1, original)
    fresh = changes8.issue(store, pid, 1, edit)
    assert accept(fresh) == 2
    with pytest.raises(Stale):
        accept(fresh)
    assert store.read(pid) == (2, edit) and store.read(other) == (1, original)
    evidence(
        "T009",
        {
            "changes": fresh["changes"],
            "expiry_seconds": 300,
            "rejected": [
                "cross-project",
                "wrong-revision",
                "at-expiry",
                "altered-body",
                "replay",
            ],
            "final_revision": 2,
        },
    )


def test_T026_independent_layer_history(dbctx):
    store = dbctx.store
    original = extract("双镜试验", ["观察刻线。", "复查水平。"])
    pid = store.create(original)
    revised = original.model_copy(deep=True)
    revised.shots[0].narration = "先确认基准线。"
    assert store.save(pid, 1, revised, "重录首镜") == 2
    expected = {
        (f"{a}/{s}", f"{b}/{s}")
        for s in ["S01", "S02"]
        for a, b in [
            ("knowledge", "voice"),
            ("knowledge", "shot"),
            ("voice", "shot"),
            ("asset", "shot"),
        ]
    }
    changed = []
    with store.tx() as db:
        for layer in ["knowledge", "asset", "shot", "voice"]:
            rows = db.execute(
                f"select v,uid,signature from ft8_{layer} where pid=?", (pid,)
            ).fetchall()
            lookup = {(v, uid): sig for v, uid, sig in rows}
            assert len(lookup) == 4
            for sid in ("S01", "S02"):
                key = f"{layer}/{sid}"
                if lookup[1, key] != lookup[2, key]:
                    changed.append(key)
        assert changed == ["voice/S01"]
        for v in (1, 2):
            assert {
                tuple(row)
                for row in db.execute(
                    "select parent,child from ft8_edge where pid=? and v=?", (pid, v)
                )
            } == expected
    with pytest.raises(ValueError, match="引用关系"), store.tx() as db:
        db.execute("insert into ft8_edge values(?,2,'voice/S01','shot/S02')", (pid,))
        layers8.index(db, pid, 2, revised)
    assert store.read(pid, 1)[1] == original
    evidence(
        "T026",
        {
            "revisions": [1, 2],
            "edges_per_revision": sorted(expected),
            "changed": changed,
            "inconsistent_edge_rejected": True,
        },
    )


def test_T036_clip_without_storyboard(flow, fake_ctx):
    # Red for 0.5 s, then blue. Cutting at the join must omit all red frames.
    src = fake_ctx.root / "split.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=red:s=96x64:r=12:d=0.5",
            "-f",
            "lavfi",
            "-i",
            "color=blue:s=96x64:r=12:d=1",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0",
            "-c:v",
            "libx264",
            str(src),
        ],
        check=True,
    )
    params = {
        "video": src.read_bytes(),
        "video_name": src.name,
        "start": 0.5,
        "length": 0.75,
        "notes": [{"sec": 0, "text": "蓝色起点"}, {"sec": 0.5, "text": "蓝色中段"}],
    }
    doc = flow(n019, **params)
    assert doc["source"] == hashlib.sha256(src.read_bytes()).hexdigest()
    assert [(x["原片秒"], x["代理秒"]) for x in doc["notes"]] == [(0.5, 0), (1, 0.5)]
    warnings = fake_ctx.latest("n019")["warnings"]
    assert any("分镜" in w for w in warnings)
    clip = fake_ctx.out / "proxy.mp4"
    pixels = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(clip),
            "-vf",
            "scale=1:1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ]
    )
    assert len(pixels) == 27 and min(pixels[2::3]) > 200 and max(pixels[::3]) < 25
    with pytest.raises(ValueError, match="批注"):
        flow(n019, **(params | {"notes": [{"sec": 0.75, "text": "越界"}]}))
    evidence(
        "T036",
        {"frames": 9, "warnings": warnings, "endpoint_rejected": True},
        src,
        clip,
        clip.with_name("annotation.json"),
    )


@pytest.fixture
def claims(flow):
    labels = ["批准图纸", "现场记录", "厂家说明", "同类参考"]
    phrases = ["法兰取六孔", "销轴已回位", "额定转速百转", "示意机构为双轴"]
    spans = [{"id": f"K{i}", "quote": p} for i, p in enumerate(phrases)]
    flow(n021, body="。\n".join(phrases), claims=spans, source="QAz", rev="C")
    flow(
        n022,
        bindings=[
            {"course": "回位", "shot": f"S{i + 1:02}", "claim": s["id"]}
            for i, s in enumerate(spans)
        ],
    )
    return {
        "reviewer": "QA-B",
        "until": "2098-11-11",
        "decisions": [
            {
                "claim": s["id"],
                "evidence": labels[i],
                "use": "实证" if i < 2 else "示意",
                "audience": "内部" if i == 1 else "公开",
                "reason": f"核对独立材料第{i + 1}行",
            }
            for i, s in enumerate(spans)
        ],
    }


def test_T043_classification_policy(flow, claims, fake_ctx):
    report = flow(n023, **claims)
    assert [row["evidence"] for row in report["decisions"].values()] == [
        "批准图纸",
        "现场记录",
        "厂家说明",
        "同类参考",
    ]
    for idx in (2, 3):
        altered = deepcopy(claims)
        altered["decisions"][idx]["use"] = "实证"
        with pytest.raises(ValueError, match="实证"):
            flow(n023, **altered)
    evidence(
        "T043",
        {"rejected_as_fact": ["厂家说明", "同类参考"]},
        fake_ctx.out / "review.json",
    )


def test_T046_decision_lifetime_and_audience(flow, claims, fake_ctx):
    doc = flow(n023, **claims)
    assert doc["review"] == "QA-B" and doc["until"] == "2098-11-11"
    assert doc["decisions"] == {
        row["claim"]: {k: v for k, v in row.items() if k != "claim"}
        for row in claims["decisions"]
    }
    for patch in ({"reviewer": ""}, {"until": "2000-12-01"}):
        with pytest.raises(ValueError):
            flow(n023, **(claims | patch))
    empty_reason = deepcopy(claims)
    empty_reason["decisions"][2]["reason"] = " "
    with pytest.raises(ValueError):
        flow(n023, **empty_reason)
    public = flow(n024, course="回位", audience="公开")
    text = (fake_ctx.out / "lecture.md").read_text()
    assert public["removed"] == 1 and "销轴已回位" not in text and "法兰取六孔" in text
    evidence(
        "T046",
        {"rejected": ["blank-reviewer", "expired", "blank-reason"]},
        fake_ctx.file("n023", "review.json"),
        fake_ctx.out / "lecture.md",
        fake_ctx.out / "citation.json",
    )


def test_T049_heat_in_si_units(flow, fake_ctx):
    variables = [
        {"id": "P", "value": 5400, "unit": "W"},
        {"id": "C", "value": 900, "unit": "W/K"},
        {"id": "T", "value": -8, "unit": "°C"},
    ]
    formula = [
        {"id": "O", "left": "T", "op": "+", "right": "D", "unit": "°C"},
        {"id": "D", "left": "P", "op": "/", "right": "C", "unit": "K"},
    ]
    params = {
        "variables": variables,
        "formula": formula,
        "edit": "C",
        "value": 450,
        "limit": 4,
    }
    out = flow(n025, **params)
    assert out["before"]["O"] == [-2, "°C"] and out["after"]["O"] == [4, "°C"]
    rejects = {
        "cycle": {"formula": [formula[0], formula[1] | {"left": "O"}]},
        "dimension": {"formula": [formula[0] | {"right": "P"}, formula[1]]},
        "operation": {"formula": [formula[0] | {"op": "^"}, formula[1]]},
        "bound": {"limit": 3.99},
        "zero": {"value": 0},
        "unconfirmed": {"fixed": False},
    }
    for patch in rejects.values():
        with pytest.raises(ValueError):
            flow(n025, **(params | patch))
    evidence(
        "T049",
        {"inputs": params, "rejected": list(rejects)},
        fake_ctx.out / "calculation.json",
    )


def signed(flow, revision, width, reason="复录轴套内外径与全长", reasons=None):
    params = {
        "kind": "sleeve",
        "unit": "mm",
        "outer_diameter": 47,
        "bore_diameter": 23,
        "thickness": width,
    }
    tolerances = {"outer_diameter": 0.05, "bore_diameter": 0.02, "thickness": 0.07}
    body = f"""sheet=Q711
rev={revision}
projection=third
scale=1:1
hole_type=through
kind=sleeve
unit=mm
bore_diameter=23±0.02
outer_diameter=47±0.05
thickness={width}±0.07"""
    flow(n029, body=body)
    flow(n030)
    flow(
        n031,
        operator="qa-1",
        params=params,
        tolerance=tolerances,
        reason=reason,
        reasons=reasons or {},
    )
    return flow(n032, sheet="Q711", rev=revision, reviewer="qa-2", accept=True)


def test_T065_edit_revert_and_reject_for_five_families(flow):
    cases = {
        "flange": ({"hole_count": 5}, {"hole_count": 2}, 7),
        "panel": ({"edge_x": 19}, {"edge_x": 1}, 5),
        "gasket": ({"thickness": 1.2}, {"pitch_diameter": 136}, 10),
        "shaft": ({"steps": [{"D": 29, "L": 31}, {"D": 24, "L": 18}]}, {"hole": 27}, 3),
        "mount": (
            {"holes": [{"x": 13, "y": -8, "d": 9, "depth": 5}]},
            {"holes": [{"x": 13, "y": -8, "d": 9, "depth": 13}]},
            1,
        ),
    }
    report = {}
    for family, (delta, invalid, count) in cases.items():
        prev = flow(n033, family=family)
        new = flow(n033, family=family, edits=delta)
        assert new["features"] != prev["features"] and new["id"] != prev["id"]
        assert len({row["id"] for row in new["features"]}) == count
        assert new["params"] == prev["params"] | delta
        flow(n034)
        readback = flow(n035)
        assert readback["passed"] and len(readback["measurements"]) == count
        with pytest.raises(ValueError):
            flow(n033, family=family, edits=invalid)
        assert (
            flow(n033, family=family, edits={k: prev["params"][k] for k in delta})
            == prev
        )
        report[family] = {
            "before": prev["id"],
            "after": new["id"],
            "edit": delta,
            "rejected": invalid,
            "count": count,
            "roundtrip": readback["passed"],
            "reverted": True,
        }
    evidence("T065", report)


def test_T067_persistent_signed_recipe(flow, fake_ctx):
    decision = signed(flow, "J", 67)
    old = flow(n033, source="已签尺寸")
    recipe = fake_ctx.file("n033", "recipe.json")
    original = recipe.read_bytes()
    assert (
        old["unit"] == "mm" and old["generator"] and old["signature"] == decision["id"]
    )
    with pytest.raises(ValueError, match="改写"):
        flow(n033, source="已签尺寸", edits={"thickness": 70})
    revised = signed(flow, "K", 72)
    with pytest.raises(ValueError, match="过期"):
        flow(n034)
    new = flow(n033, source="已签尺寸")
    assert new["signature"] == revised["id"] != old["signature"]
    assert new["id"] != old["id"] and new["params"]["thickness"] == 72
    assert old["params"]["thickness"] == 67 and recipe.read_bytes() == original
    with fake_ctx.store.tx() as db:
        history = db.execute(
            "select version,result from studio_run where pid=? and op='n033' order by seq",
            (fake_ctx.pid,),
        ).fetchall()
        assert [json.loads(x[1])["data"] for x in history] == [old, new]
    evidence(
        "T067",
        {
            "versions": [x[0] for x in history],
            "previous": old,
            "latest": new,
            "stale_build_rejected": True,
            "overwrite_rejected": True,
            "old_bytes_preserved": True,
        },
    )


def mount(flow, alt=False):
    holes = [
        {"x": -17, "y": 9, "d": 11, "depth": 4},
        {"x": 23, "y": -13, "d": 7, "depth": None},
    ]
    if alt:
        holes = [{"x": 0, "y": -3, "d": 15, "depth": None}]
    recipe = flow(
        n033, family="mount", edits={"w": 103, "h": 69, "t": 13, "holes": holes}
    )
    flow(n034)
    result = flow(n035)
    assert result["passed"]
    return recipe


def assembly():
    def body(key, part, parent, offset, joint, axis, limits, drive):
        return {
            "id": key,
            "part": part,
            "rev": "C",
            "parent": parent,
            "offset": offset,
            "joint": joint,
            "axis": axis,
            "limits": limits,
            "drive": drive,
            "radius": 1,
        }

    return [
        body("Hub", "Frame", "", [1, 2, 3], "fixed", "z", [0, 0], 0),
        body("Arm", "Link", "Hub", [5, 0, 0], "hinge", "y", [-90, 55], -90),
        body("Top", "Pad", "Arm", [9, 0, 2], "slider", "x", [-5, 4], -5),
        body("Low", "Pad", "Arm", [-6, 0, -2], "slider", "x", [-5, 4], 4),
    ]


def test_T073_rotated_parent_repeated_child(flow, fake_ctx):
    parts = assembly()
    result = flow(
        n037, parts=parts, focus="Top", replace={"Pad": {"from": "C", "to": "D"}}
    )
    assert [x["rev"] for x in result["items"]] == ["C", "C", "D", "D"]
    output = flow(n038, frames=3, fps=8)
    start, _, terminal = output["frames"]
    assert start["Top"]["xyz"] == [15, 2, 5]
    # Rotation about Y by -90 degrees maps (x,y,z) to (-z,y,x).
    assert terminal["Top"]["xyz"] == pytest.approx([4, 2, 7])
    assert terminal["Low"]["xyz"] == pytest.approx([8, 2, 1])
    with pytest.raises(ValueError, match="重复实例"):
        flow(n037, parts=parts + [parts[-1]], focus="Top")
    evidence(
        "T073",
        {
            "identity_rejected": True,
            "expected_final": {"Top": [4, 2, 7], "Low": [8, 2, 1]},
        },
        fake_ctx.file("n037", "assembly.json"),
        fake_ctx.file("n038", "poses.json"),
    )


def test_T076_signed_travel_limits(flow, fake_ctx):
    parts = assembly()
    results = {}
    for driver in [-5, 0, 4]:
        parts[2]["drive"] = driver
        flow(n037, parts=parts, focus="Top")
        positions = [f["Top"]["drive"] for f in flow(n038, frames=5)["frames"]]
        assert positions == [driver * i / 4 for i in range(5)]
        results[str(driver)] = positions
    for bad in [
        {"drive": -5.001},
        {"drive": 4.001},
        {"limits": [1, 5]},
        {"limits": [3, -2]},
        {"limits": [0, 0], "drive": 0},
        {"joint": "free"},
    ]:
        with pytest.raises(ValueError):
            flow(n037, parts=parts[:2] + [parts[2] | bad], focus="Top")
    for field in ["axis", "parent", "limits", "drive"]:
        incomplete = deepcopy(parts)
        del incomplete[2][field]
        with pytest.raises(ValueError, match="欠约束"):
            flow(n037, parts=incomplete, focus="Top")
    # Independent integer oracle for three coupled sliders: both end stops
    # constrain the middle slider. No absolute range is supplied for it.
    rig = assembly()
    rig.append(rig[2] | {"id": "Mid", "offset": [1, 0, 4], "drive": 1})
    for item in rig:
        item.pop("limits")
    rig[2]["drive"] = 0
    rig[3]["drive"] = 2
    stops = [
        {"joint": "Arm", "reference": "BASE", "low": -90, "high": 30},
        {"joint": "Top", "reference": "BASE", "low": -5, "high": 6},
        {"joint": "Low", "reference": "BASE", "low": -1, "high": 2},
        {"joint": "Mid", "reference": "Top", "low": -2, "high": 1},
        {"joint": "Low", "reference": "Mid", "low": -1, "high": 3},
    ]
    feasible = [
        (t, m, l)
        for t in range(-5, 7)
        for m in range(-7, 8)
        for l in range(-1, 3)
        if -2 <= m - t <= 1 and -1 <= l - m <= 3
    ]
    oracle = {
        k: [min(seq), max(seq)]
        for k, seq in zip(
            ["Top", "Mid", "Low"], zip(*feasible, strict=True), strict=True
        )
    }
    solved = flow(x211, parts=rig, stops=stops)
    limits = {r["id"]: r["limits"] for r in solved["parts"]}
    assert limits == oracle | {"Arm": [-90, 30], "Hub": [0, 0]}
    with pytest.raises(ValueError, match="欠约束"):
        flow(x211, parts=rig, stops=stops[:1] + stops[3:])
    with pytest.raises(ValueError, match="无解"):
        flow(x211, parts=rig, stops=stops + [stops[3] | {"low": 2, "high": 3}])
    with pytest.raises(ValueError, match="越界"):
        flow(x211, parts=rig[:-1] + [rig[-1] | {"drive": 2}], stops=stops)
    with pytest.raises(ValueError, match="耦合"):
        flow(x211, parts=rig, stops=stops + [stops[3] | {"reference": "Arm"}])
    evidence(
        "T076",
        {
            "solver_verified": True,
            "integer_feasible_count": len(feasible),
            "oracle": oracle,
            "computed": limits,
            "rejected": [
                "unanchored-component",
                "infeasible-cycle",
                "relative-overrun",
                "cross-axis",
            ],
            "accepted": results,
            "rejected_drives": [-5.001, 4.001],
            "invalid_limits": [[1, 5], [3, -2], [0, 0]],
            "missing": ["axis", "parent", "limits", "drive"],
        },
        fake_ctx.file("x211", "travel.json"),
    )


def test_T079_contact_time_and_uncovered_pairs(flow, fake_ctx):
    parts = assembly()
    parts += [
        parts[2]
        | {
            "id": "Pass",
            "part": "Plunger",
            "parent": "Hub",
            "offset": [0, 10, 0],
            "axis": "y",
            "limits": [-20, 0],
            "drive": -20,
        }
    ]
    flow(n037, parts=parts, focus="Pass")
    flow(n038, frames=5, fps=10)
    report = flow(n039, clearance=1)
    # Two 1 mm radii, 1 mm gap. Relative speed is 50 mm/s.
    (hit,) = [x for x in report["hits"] if x["pair"] == ["Hub", "Pass"]]
    assert (hit["start"], hit["end"]) == pytest.approx((0.14, 0.26))
    assert hit["method"] == "linear-exact" and report["step"] == 0.1
    assert ["Hub", "Top"] in report["incomplete"] and ["Hub", "Pass"] not in report[
        "incomplete"
    ]
    assert report["solid_test"] is False
    flow(n038, frames=5, fps=10, explode=1)
    with pytest.raises(ValueError, match="爆炸"):
        flow(n039)
    evidence(
        "T079",
        {"analytic": [0.14, 0.26], "exploded_rejected": True},
        fake_ctx.file("n039", "contacts.json"),
        fake_ctx.file("n037", "assembly.json"),
    )


def test_T081_local_blender_same_view_and_pbr(flow, fake_ctx):
    if not (
        shutil.which("blender")
        or Path("/Applications/Blender.app/Contents/MacOS/Blender").is_file()
    ):
        pytest.skip("Local Blender required to verify the image pair")
    mount(flow)
    result = flow(n041, render=True, angle=31, elevation=53, finish="青铜")
    before, after = [
        fake_ctx.file("n041", name + ".png") for name in ("before", "after")
    ]
    glb = fake_ctx.file("n041", "finish.glb")
    original, mesh = n034.read_glb(fake_ctx.file("n034", "part.glb").read_bytes())
    revised, changed = n034.read_glb(glb.read_bytes())
    assert mesh == changed and original["materials"] != revised["materials"]
    pbr = revised["materials"][0]["pbrMetallicRoughness"]
    assert pbr["metallicFactor"] == 0.78 and pbr["roughnessFactor"] == 0.29
    images = [Image.open(file).convert("RGB") for file in (before, after)]
    assert [im.size for im in images] == [(720, 540)] * 2
    masks = []
    for im in images:
        bg = im.getpixel((1, 1))
        channels = ImageChops.difference(im, Image.new("RGB", im.size, bg)).split()
        masks.append(
            ImageChops.lighter(ImageChops.lighter(*channels[:2]), channels[2]).point(
                lambda i: 255 if i > 15 else 0
            )
        )
    union = ImageChops.lighter(*masks).histogram()[255]
    overlap = ImageChops.darker(*masks).histogram()[255] / union
    changed_pixels = sum(ImageChops.difference(*images).convert("L").histogram()[10:])
    assert union > 20000 and overlap > 0.92 and changed_pixels > 10000
    with pytest.raises(ValueError):
        flow(n041, finish="未登记材质")
    evidence(
        "T081",
        {
            "settings": result["settings"],
            "pbr": pbr,
            "mesh_unchanged": True,
            "foreground_iou": overlap,
            "changed_pixels": changed_pixels,
        },
        before,
        after,
        glb,
        fake_ctx.file("n041", "look.json"),
    )


def test_T063_field_evidence_persists(flow, fake_ctx):
    initial = signed(flow, "F", 68)
    first = fake_ctx.file("n032", "decision.json")
    assert json.loads(first.read_text()) == initial
    fields = initial["fields"]
    assert set(fields) >= {"thickness", "outer_diameter", "bore_diameter"}
    assert len({row["signature"] for row in fields.values()}) == len(fields)
    for row in fields.values():
        assert row["reason"] == "复录轴套内外径与全长"
        assert row["reviewer"] == "qa-2" and row["operator"] == "qa-1"
        assert row["approved"] and row["raw"] == initial["raw"]
        assert row["extractor"] and row["anchors"] and len(row["signature"]) == 64
    changed = signed(
        flow, "F", 68, "二次独立核定原图三处尺寸", {"thickness": "依据第十行核定长度"}
    )
    assert changed["fields"]["thickness"]["reason"] == "依据第十行核定长度"
    assert changed["fields"]["thickness"]["reason_scope"] == "field"
    assert changed["fields"]["bore_diameter"]["reason_scope"] == "sheet"
    assert all(
        changed["fields"][k]["signature"] != v["signature"] for k, v in fields.items()
    )
    with pytest.raises(ValueError):
        flow(n032, sheet="Q711", rev="E", reviewer="qa-2", accept=True)
    evidence(
        "T063",
        {
            "first": fields,
            "reason_change_invalidates_prior_signature": True,
            "wrong_revision_rejected": True,
        },
        fake_ctx.file("n032", "decision.json"),
        fake_ctx.file("n030", "callouts.json"),
    )


def test_T071_identified_tolerances_and_readback(flow, fake_ctx):
    approval = signed(flow, "G", 65)
    design = flow(n033, source="已签尺寸")
    flow(n034)
    report = flow(n035, epsilon=0.0002)
    assert report["passed"]
    names = ("x", "y", "d", "z", "depth")
    measured = {f["id"]: {key: f[key] for key in names} for f in design["features"]}
    limits = {k: {axis: 0.02 for axis in names} for k in measured}
    limits["R00"]["d"] = 0.05
    measured["C00"]["d"] += 0.02
    measured["R00"]["d"] += 0.051
    with pytest.raises(ValueError):
        flow(n036, observed=measured, limits=limits, authority="")
    disposition = flow(
        n036, observed=measured, limits=limits, authority="Q711-G-ACCEPT"
    )
    assert disposition["quarantined"] and disposition["fail"] == ["R00.d"]
    assert disposition["manufacturing_approved"] is False
    table = fake_ctx.file("n036", "inspection.csv")
    with table.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 10 and {(r["feature"], r["axis"]) for r in rows} == {
        (fid, axis) for fid in measured for axis in names
    }
    for row in rows:
        assert row["authority"] == "Q711-G-ACCEPT" and row["source"] == approval["id"]
        assert row["step"] == report["step"] and row["recipe"] == design["id"]
        assert float(row["step_epsilon_mm"]) == 0.0002
        assert abs(float(row["step_mm"]) - float(row["nominal_mm"])) <= 0.0002
        expected = "超差" if row["feature"] == "R00" and row["axis"] == "d" else "限内"
        assert row["status"] == expected
    with pytest.raises(ValueError, match="隔离"):
        flow(n044, **PERMIT)
    evidence(
        "T071",
        {
            "outside": ["R00.d"],
            "at_limit": ["C00.d"],
            "empty_authority_rejected": True,
            "external_package_blocked": True,
        },
        table,
        fake_ctx.file("n035", "inspection.json"),
        fake_ctx.file("n036", "disposition.json"),
    )


PERMIT = {
    "engineering": "reader",
    "visual": "optic",
    "rights": "author",
    "until": "2097-04-05",
    "consent": True,
}


def test_T085_distinct_bores_yield_same_approved_shell(flow, fake_ctx):
    profiles, bodies, shells = [], [], []
    for alternative in (False, True):
        design = mount(flow, alt=alternative)
        with pytest.raises(ValueError):
            flow(n044, **(PERMIT | {"rights": "READER"}))
        with pytest.raises(ValueError):
            flow(n044, **(PERMIT | {"consent": False}))
        report = flow(n044, **PERMIT)
        path = fake_ctx.file("n044", "shell.zip")
        with zipfile.ZipFile(path) as z:
            assert z.namelist() == ["shell.glb"] and not z.comment
            raw = z.read("shell.glb")
        assert hashlib.sha256(raw).hexdigest() == report["shell"]
        g, _ = n034.read_glb(raw)
        assert g["nodes"] == [{"mesh": 0, "name": "Shell"}]
        positions = g["accessors"][0]
        assert positions["count"] == 24
        assert positions["max"] == pytest.approx([0.05, 0.0325, 0.015])
        assert positions["min"] == pytest.approx([-0.05, -0.0325, 0])
        assert (
            sum(
                g["accessors"][p["indices"]]["count"]
                for p in g["meshes"][0]["primitives"]
            )
            == 12 * 3
        )
        profiles.append(design["params"])
        bodies.append(report["step"])
        shells.append(report["shell"])
    assert bodies[0] != bodies[1] and shells[0] == shells[1]
    evidence(
        "T085",
        {
            "input": profiles,
            "steps": bodies,
            "shells": shells,
            "triangles": 12,
            "blocked": ["missing-consent", "duplicate-reviewer"],
        },
        path,
    )


def test_T086_reopened_shell_metadata_and_binary_controls(flow, fake_ctx, tmp_path):
    mount(flow)
    flow(n044, **PERMIT)
    with zipfile.ZipFile(fake_ctx.file("n044", "shell.zip")) as z:
        raw = z.read("shell.glb")
    n044.audit(raw)
    base, binary = n034.read_glb(raw)
    examples = {
        "hidden-node": lambda g: g["nodes"].append({"mesh": 0, "name": "Inner"}),
        "texture": lambda g: g.update(textures=[{"source": 0}]),
        "embedded-texture": lambda g: g["materials"][0].update(
            texture="restricted.png"
        ),
        "filename": lambda g: g["materials"][0].update(name="private-drawing.dxf"),
        "font": lambda g: g["materials"][0].update(font="PrivateFont.ttf"),
        "font-name": lambda g: g["materials"][0].update(name="private-font.otf"),
        "extras": lambda g: g["asset"].update(extras={"owner": "QA"}),
        "serial-name": lambda g: g["materials"][0].update(name="SN-B007-99889"),
        "serial-key": lambda g: g["materials"][0].update(serial="BAN-1234"),
        "data-in-accessor": lambda g: g["accessors"][0].update(name="SN-X001"),
        "unreferenced-tail": lambda g: None,
    }
    rejected, accepted = [], []
    for key, alter in examples.items():
        changed = deepcopy(base)
        alter(changed)
        path = tmp_path / f"{key}.glb"
        n034.write_glb(
            path, changed, binary + (b"SN-X0007" if key == "unreferenced-tail" else b"")
        )
        try:
            n044.audit(path.read_bytes())
        except ValueError:
            rejected.append(key)
        else:
            accepted.append(key)
    evidence(
        "T086",
        {
            "clean_accepted": True,
            "rejected": rejected,
            "unexpected_acceptances": accepted,
        },
        fake_ctx.file("n044", "shell.zip"),
    )
    assert not accepted, accepted
