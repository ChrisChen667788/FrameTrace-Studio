"""CPU-only metrology recipes and per-part STEP import for nominal Scene assemblies."""

import csv
import io
import tempfile
from pathlib import Path

from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.gp import gp_Trsf

from . import cg_precision_stage as g
from . import cg_precision_stage_motion as m
from .cg_assembly_next import Scene
from .cg_assembly_next_reopen import _hash, _load, _persist
from .cg_field import require
from .fusion import sha
from .industrial_review.common import digest, fields


def bind(scene, solids, limit=0.01):
    """BOM instances use the local bounding centre; no inferred unit or scale repair."""
    g.finite(limit)
    require(
        limit >= 0 and set(solids) == {scene.nodes[n]["part"] for n in scene.bodies},
        "未绑定全部在用零件或包含多余件",
    )
    mounted = {}
    for name, shape in solids.items():
        b = g.bounds(g.valid(shape))
        nominal = scene.parts[name]["mm"]
        require(
            all(abs(b[i + 3] - b[i] - nominal[i]) <= limit + g.EPS for i in range(3)),
            "图样与 STEP 尺寸不符",
        )
        mounted[name] = g.pose(shape, [-(a + c) * 0.5 for a, c in zip(b[:3], b[3:])])
    instances = {}
    for name in scene.bodies:
        t = gp_Trsf()
        t.SetValues(*(x for row in scene.matrices[name][:3] for x in row))
        instances[name] = BRepBuilderAPI_Transform(
            mounted[scene.nodes[name]["part"]], t, False
        ).Shape()
    return instances


def job_body(root, job):
    fields(job, "scene files tolerance_mm minimum_mm seats moves routes")
    scene = Scene(job["scene"])
    models = {}
    seen = {}
    for name, asset in job["files"].items():
        fields(asset, "file sha256")
        relative = Path(asset["file"])
        require(
            not relative.is_absolute() and relative.name == str(relative),
            "文件必须与清单同目录",
        )
        models[name], seen[name] = g.read_step(root / relative, _hash(asset["sha256"]))
    bodies = bind(scene, models, job["tolerance_mm"])
    check = m.audit(bodies, job["minimum_mm"], job["seats"])
    correction = (
        m.rework(bodies, job["moves"], job["minimum_mm"], job["seats"])
        if job["moves"]
        else None
    )
    return {
        "scene": scene.pin,
        "sources": seen,
        "check": check,
        "correction": correction,
        "routes": {
            key: m.route(bodies, key, legs) for key, legs in job["routes"].items()
        },
        "signed_off": False,
    }


def gauge_study(s, radius, shift, duration, face=None):
    g.finite(radius, shift, duration)
    require(shift > 0 and duration > 0, "行程和时长须为正")
    holes = g.bores(s)
    eligible = [
        h for h in holes if h["through"] and (face is None or h["face"] == face)
    ]
    require(bool(eligible), "缺少符合的 Z 轴通孔")
    selected = max(eligible, key=lambda h: h["radius"])
    pin = m.gauge(selected, radius)
    final = g.pose(pin, (shift, 0, 0))
    clearance = g.joint(s, pin)
    end = g.joint(s, final)
    stroke = m.stroke(s, pin, (shift, 0, 0), duration)
    z = sum(selected["z"]) / 2
    cut = g.section(s, (0, 0, z))
    report = g.section_report(cut)
    centered = m.audit({"body": s, "gauge": pin})
    return {
        "bore_count": len(holes),
        "holes": holes,
        "selected": selected,
        "gap_mm": clearance["gap_mm"],
        "start": clearance,
        "finish": end,
        "overlap_mm3": end["overlap_mm3"],
        "stroke": stroke,
        "first_contact_s": stroke["time_s"]
        if stroke["state"] in ("initial", "limit")
        else None,
        "section_mm2": report["area_mm2"],
        "section": report,
        "z_mm": z,
        "rejected_box_pairs": [
            r["pair"] for r in centered["inspections"] if r["state"] == "clear"
        ],
        "ligaments": m_ligaments(holes),
    }, cut


def m_ligaments(holes):
    require(len(holes) <= 1000, "孔数超出配对上限")
    return g.ligaments(holes)


def contour_csv(section):
    out = io.StringIO()
    f = csv.writer(out, lineterminator="\n")
    f.writerow(["edge", "station", "x_mm", "y_mm", "z_mm"])
    for i, curve in enumerate(g.profiles(section, 48)):
        for j, point in enumerate(curve):
            f.writerow([i, j, *[f"{v:.9f}" for v in point]])
    return out.getvalue().encode()


def report(source, args, expected=None):
    fields(args, "radius shift duration face")
    shape, pin = g.read_step(source, expected)
    result, plane = gauge_study(shape, **args)
    csv_bytes = contour_csv(plane)
    import hashlib

    return dict(
        schema="precision.1",
        source_sha256=pin,
        request=args,
        **g.describe(shape),
        **result,
        section_sha256=hashlib.sha256(csv_bytes).hexdigest(),
        signed_off=False,
    ), csv_bytes


def publish(source, args, dest, expected=None):
    require(
        dest.parent.is_dir()
        and dest.resolve() == dest
        and not dest.exists()
        and not dest.is_symlink(),
        "需要新输出目录",
    )
    result, data = report(source, args, expected)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        stage = Path(temp) / "bundle"
        stage.mkdir()
        (stage / "section.csv").write_bytes(data)
        _persist(stage / "report.json", result)
        require(
            digest(_load(stage / "report.json")) == digest(result)
            and sha(stage / "section.csv") == result["section_sha256"],
            "写后复读失败",
        )
        require(not dest.exists() and not dest.is_symlink(), "目标已占用")
        stage.rename(dest)
    return {
        "pin": digest(result),
        "source_sha256": result["source_sha256"],
        "signed_off": False,
    }


def replay(source, folder, pin):
    require(
        folder.resolve() == folder
        and {p.name for p in folder.iterdir()} == {"section.csv", "report.json"},
        "交接内容不完整或存在额外文件",
    )
    doc = _load(folder / "report.json")
    section = folder / "section.csv"
    require(
        digest(doc) == _hash(pin)
        and not section.is_symlink()
        and section.is_file()
        and sha(section) == doc["section_sha256"],
        "交接件已改变",
    )
    actual, curves = report(source, doc["request"], doc["source_sha256"])
    require(
        digest(actual) == pin and curves == section.read_bytes(), "重新计算与归档不一致"
    )
    return {
        "matched": True,
        "pin": pin,
        "source_sha256": doc["source_sha256"],
        "signed_off": False,
    }
