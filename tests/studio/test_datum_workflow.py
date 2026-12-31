"""Full workbench path, including reading real paired geometry and signed artifacts."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from xml.etree import ElementTree

import pytest

from frametrace.geometry_next import six_views as sv
from frametrace.geometry_next.datum_geometry import TREE
from frametrace.studio_ops import n033, n034, n035, x209
from frametrace.workbench import checked, execute

from .test_datum_pixels import pack

OPS = {m.__name__.split(".")[-1]: m for m in (n033, n034, n035, x209)}
SAMPLE = Path(__file__).resolve().parents[2] / "examples/industrial/six-views.json"


def plates(packet, points, shift=False):
    # Independent camera oracle, no production projection helpers.
    pts = deepcopy(points)
    if shift:
        pts[1][0] += 0.5
        pts[3][2] -= 0.5
    for i, key in enumerate(("front", "back", "right", "left", "top", "bottom")):
        coords = []
        for x, y, z in pts:
            u, v = [(x, -z), (-x, -z), (y, -z), (-y, -z), (x, -y), (x, y)][i]
            coords.append([round(960 + 4 * u), round(540 + 4 * v)])
        packet["views"][key] = {
            "origin_mm": [0, 0, 0],
            "center_px": [960, 540],
            "px_per_mm": 4,
            "points_px": coords,
        }
    return packet


def run(ctx, raw=None, source=sv.EXTERNAL):
    fields = {"mode": sv.MODE, "geometry": source, "tol": 0.05, "pixels": 0.75}
    uploads = {}
    if raw is not None:
        uploads["observed"] = (
            "input.zip" if raw.startswith(b"PK") else "input.json",
            raw,
        )
    return execute(ctx.store, ctx.pid, 1, "x209", fields, uploads, OPS)


def read(ctx, receipt, name="datum-audit.json"):
    return json.loads(checked(ctx.store, receipt, name).read_bytes())


def drawing(ctx, family="panel"):
    for op in ("n033", "n034", "n035"):
        execute(
            ctx.store,
            ctx.pid,
            1,
            op,
            {"family": family} if op == "n033" else {},
            {},
            OPS,
        )
    row = run(ctx, source=TREE)
    assert row["result"]["data"]["state"] == "template"
    doc = read(ctx, row, "view-template.json")
    geo = read(ctx, row, "geometry-readback.json")
    doc["drawing_id"] = "DEMO/01"
    assert doc["binding"]["mesh_sha256"] == geo["mesh_sha256"]
    assert set(doc["limits_mm"]) == {x["name"] for x in geo["checks"]}
    doc["limits_mm"] = dict.fromkeys(doc["limits_mm"], 0.05)
    return doc, geo["mesh_anchors_mm"]


def test_pair_to_six_plates_and_recheck(dbctx):
    doc, points = drawing(dbctx)
    raw = pack(plates(doc, points))
    first = run(dbctx, raw, TREE)
    good = read(dbctx, first)
    assert good["state"] == "review" and not good["independent_acceptance"]
    assert not good["manufacturing_approved"] and good["input_kind"] == "marker_png"
    assert len(good["frames"]) == len(good["baselines"]) == 6
    assert len(good["projections"]) == 24
    assert good["input_sha256"] == hashlib.sha256(raw).hexdigest()
    altered = pack(plates(doc, points, True))
    second = run(dbctx, altered, TREE)
    bad = read(dbctx, second)
    assert bad["state"] == "blocked" and not bad["failed_dimensions"]
    errors = [r for r in bad["projections"] if r["camera_exceeded"]]
    assert len(errors) == 8 and {r["point"] for r in errors} == {"B", "D"}
    assert bad["failed_projections"] == 8 and len(bad["issues"]) == 1
    assert "8 / 24" in second["result"]["summary"]
    assert second["result"]["rows"][0]["结果"] == "超限"
    svg = checked(dbctx.store, second, "residuals.svg").read_bytes()
    assert ElementTree.fromstring(svg).tag.endswith("svg")
    assert checked(dbctx.store, first, "input.zip").read_bytes() == raw
    assert read(dbctx, first) == good
    assert read(dbctx, run(dbctx, raw, TREE)) == good


def test_limits_and_pair_identity(dbctx):
    doc, points = drawing(dbctx, "flange")
    plates(doc, points)
    doc["limits_mm"]["span.x"] = 0
    out = read(dbctx, run(dbctx, json.dumps(doc).encode(), TREE))
    assert out["state"] == "blocked" and "span.x" in out["failed_dimensions"]
    for key, val in [
        ("revision", True),
        ("project", "other"),
        ("step_sha256", "0" * 64),
        ("mesh_sha256", "0" * 64),
    ]:
        bad = deepcopy(doc)
        bad["binding"][key] = val
        with pytest.raises(ValueError, match="摘要已变"):
            run(dbctx, json.dumps(bad).encode(), TREE)
    doc["limits_mm"].pop("span.x")
    with pytest.raises(ValueError, match="限值"):
        run(dbctx, json.dumps(doc).encode(), TREE)


def test_reported_and_measured_frames_distinguished(dbctx):
    doc = json.loads(SAMPLE.read_bytes())
    t = read(dbctx, run(dbctx), "view-template.json")
    assert not t["drawing_id"] and t.keys() == doc.keys()
    r = read(dbctx, run(dbctx, SAMPLE.read_bytes()))
    assert r["state"] == "review" and not r["frames"]
    assert r["input_kind"] == "reported_pixels" and r["geometry"] is None
    doc["export_to_world"][0][3] = 1
    moved = read(dbctx, run(dbctx, json.dumps(doc).encode()))
    assert moved["translated"] and moved["state"] == "blocked"
    assert moved["max_error_px"] == 0 and moved["max_camera_error_px"] == 4
    doc["export_to_world"][0][3] = 0
    for p in doc["export_mm"]:
        p[0] *= -1
    mirror = read(dbctx, run(dbctx, json.dumps(doc).encode()))
    assert (
        mirror["state"] == "blocked"
        and mirror["mirrored"]
        and mirror["max_span_error_mm"] == 0
    )


def test_invalid_input_not_normalized(dbctx):
    payload = SAMPLE.read_bytes()
    with pytest.raises(ValueError, match="重复"):
        run(dbctx, b'{"drawing_id":"other",' + payload.strip()[1:])
    for matrix_value, reason in [(1.1, "缩放"), (-1, "镜像"), (True, "数值")]:
        doc = json.loads(payload)
        doc["design_to_world"][0][0] = matrix_value
        with pytest.raises(ValueError, match=reason):
            run(dbctx, json.dumps(doc).encode())


def test_restore_world_transform_after_block_and_reexport(dbctx):
    from io import BytesIO
    from zipfile import ZipFile

    # A non-default, right-handed assembly pose. Resetting to identity must not
    # pass as recovery. Project the six plates independently of the app.
    def world(points):
        return [[3 - y, 5 + x, 2 + z] for x, y, z in points]

    doc, points = drawing(dbctx)
    pose = [[0, -1, 0, 3], [1, 0, 0, 5], [0, 0, 1, 2], [0, 0, 0, 1]]
    doc.update(design_to_world=pose, export_to_world=deepcopy(pose))
    original = pack(plates(doc, world(points)))
    first = run(dbctx, original, TREE)
    good = read(dbctx, first)
    assert good["state"] == "review" and not good["failed_projections"]
    shifted = deepcopy(doc)
    shifted["export_to_world"][0][3] += 1.5
    altered = pack(shifted)
    second = run(dbctx, altered, TREE)
    bad = read(dbctx, second)
    assert bad["state"] == "blocked" and bad["translated"]
    assert bad["failed_projections"] == 16
    assert {p["view"] for p in bad["projections"] if p["camera_exceeded"]} == {
        "front",
        "back",
        "top",
        "bottom",
    }
    assert not bad["failed_dimensions"] and bad["max_camera_error_px"] == pytest.approx(
        6, abs=0.01
    )

    # A fresh export may carry another STEP file digest. Keep the new binding,
    # recovering only the verified transform from the prior observation package.
    fresh, measured = drawing(dbctx)
    with ZipFile(
        BytesIO(checked(dbctx.store, first, "input.zip").read_bytes())
    ) as archive:
        prior = json.loads(archive.read("measurements.json"))
    fresh["design_to_world"] = pose
    fresh["export_to_world"] = prior["export_to_world"]
    regenerated = pack(plates(fresh, world(measured)))
    third = run(dbctx, regenerated, TREE)
    restored = read(dbctx, third)
    assert len({r["rid"] for r in (first, second, third)}) == 3
    assert restored["state"] == "review" and not restored["translated"]
    assert restored["geometry"]["step_sha256"] == fresh["binding"]["step_sha256"]
    assert restored["geometry"]["mesh_sha256"] == fresh["binding"]["mesh_sha256"]
    assert restored["input_sha256"] == hashlib.sha256(regenerated).hexdigest()
    for field in (
        "baselines",
        "projections",
        "failed_dimensions",
        "issues",
        "export_world_mm",
    ):
        assert restored[field] == good[field]
    for report in (good, bad, restored):
        assert (
            not report["manufacturing_approved"]
            and not report["independent_acceptance"]
        )
    for row, snapshot, raw in ((first, good, original), (second, bad, altered)):
        assert read(dbctx, row) == snapshot
        assert checked(dbctx.store, row, "input.zip").read_bytes() == raw
