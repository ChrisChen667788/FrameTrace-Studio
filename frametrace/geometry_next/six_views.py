"""Revision-bound X209 flow. Read calibrated observations, never infer a missing view."""

from __future__ import annotations

import hashlib
import json
import re

from ..production import dump, need, real, result
from . import datum_pixels, datum_review
from .datum_reconstruction import recover
from .datum_review import AXES, LABELS, NAMES

MODE = "六视图 · 基准与投影"
EXTERNAL = "独立测点"
SCHEMA = "frametrace.datum-views/1"
IDENTITY = [[int(i == j) for j in range(4)] for i in range(4)]


def _template(ctx, geometry):
    packet = {
        "schema": SCHEMA,
        "drawing_id": "",
        "design_to_world": IDENTITY,
        "export_to_world": IDENTITY,
        "views": {
            key: {
                "center_px": [None] * 2,
                "origin_mm": [None] * 3,
                "px_per_mm": None,
                "points_px": [[None, None] for _ in NAMES],
            }
            for key in AXES
        },
    }
    if geometry is None:
        for src in ("reference_mm", "export_mm"):
            packet[src] = [[None] * 3 for _ in NAMES]
    else:
        packet["binding"] = _binding(ctx, geometry)
        packet["limits_mm"] = {row["name"]: None for row in geometry["checks"]}
    return packet


def _binding(ctx, geometry):
    return {
        "project": ctx.pid,
        "revision": ctx.v,
        **{k: geometry[k] for k in ("source", "step_sha256", "mesh_sha256")},
    }


def _object(pairs):
    out = dict(pairs)
    need(len(out) == len(pairs), "实测文件包含重复字段")
    return out


def _observations(raw):
    need(type(raw) is bytes and bool(raw), "测点文件为空")
    if raw.startswith(b"PK"):
        return datum_pixels.unpack(raw)
    need(len(raw) <= 256 * 1024, "实测 JSON 限 256 KiB")
    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_object), {}
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("请检查实测 JSON 或六张标记图 ZIP") from exc


# Four non-coplanar virtual datums. Distinct fractional coordinates avoid
# projecting the origin and the camera-normal endpoint onto the same pixel.
FRACTIONS = ((0, 0, 0), (1, 0.25, 0.5), (0.5, 1, 0.25), (0.25, 0.5, 1))


def _anchors(bounds):
    return [
        [bounds[k] + q * (bounds[k + 3] - bounds[k]) for k, q in enumerate(point)]
        for point in FRACTIONS
    ]


def _geometry_limits(geom, limits):
    names = {r["name"] for r in geom["checks"]}
    need(
        type(limits) is dict and names == limits.keys(),
        "请逐项提供完整的原图偏差限值，不得增删项目",
    )
    failures = []
    for row in geom["checks"]:
        value = limits[row["name"]]
        need(
            type(value) in (float, int) and 0 <= value <= 1e5,
            f"请填写 {row['name']} 的原图绝对偏差限值 mm",
        )
        step = row["step_mm"] - row["nominal_mm"]
        mesh = row["mesh_mm"] - row["nominal_mm"]
        pair = row["mesh_mm"] - row["step_mm"]
        fail = max(abs(step), abs(mesh), abs(pair)) > value
        row.update(
            limit_mm=value,
            step_delta_mm=step,
            mesh_delta_mm=mesh,
            step_to_mesh_delta_mm=pair,
            exceeded=fail,
        )
        if fail:
            failures.append(row["name"])
    return failures


def _audit(ctx, raw, geometry, tol, pixels):
    packet, marks = _observations(raw)
    need(
        type(packet) is dict
        and packet.keys() == _template(ctx, geometry).keys()
        and packet["schema"] == SCHEMA,
        "请使用与所选来源相符的六视图标定表，不能缺字段或混入其他工程的测点",
    )
    code = packet["drawing_id"]
    need(
        type(code) is str and re.fullmatch(r"[\w][\w./-]{0,95}", code),
        "请填写原图及修订代号，最多 96 字",
    )
    failed = []
    if geometry:
        binding = packet["binding"]
        need(
            type(binding) is dict
            and type(binding.get("revision")) is int
            and binding == _binding(ctx, geometry),
            "工程、修订或 STEP / GLB 摘要已变，请重新导出标定表",
        )
        failed = _geometry_limits(geometry, packet["limits_mm"])
        ref, export = (
            _anchors(geometry[k]) for k in ("step_bounds_mm", "mesh_bounds_mm")
        )
    else:
        ref, export = packet["reference_mm"], packet["export_mm"]
    reference = datum_review.world_points(ref, packet["design_to_world"])
    actual = datum_review.world_points(export, packet["export_to_world"])
    out = datum_review.compare(reference, actual, packet["views"], tol, pixels)
    out["pixel_readback"] = recover(packet["views"], reference, pixels)
    if failed:
        out["issues"].append(f"有 {len(failed)} 项几何偏差超出原图限值")
        out["state"] = "blocked"
    out.update(
        drawing_id=code,
        geometry=geometry,
        reference_world_mm=reference,
        export_world_mm=actual,
        failed_dimensions=failed,
        frames=marks,
        input_sha256=hashlib.sha256(raw).hexdigest(),
        independent_acceptance=False,
        input_kind="marker_png" if marks else "reported_pixels",
        anchor_method="axis_aligned_bounds" if geometry else "external",
    )
    return out


def _diagram(report):
    """Residual matrix. All displayed labels are fixed symbols or numeric measurements."""
    text = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 510" width="920" height="510">',
        '<rect width="920" height="510" fill="#101820" rx="16"/>',
        '<g font-family="system-ui, sans-serif" font-size="18" fill="#e3ecf4">',
    ]

    def label(x, y, msg, fill="#d5e0ea", size=18):
        text.append(
            f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}">{msg}</text>'
        )

    label(30, 42, "六视图投影差值", size=24)
    label(
        340, 42, f"单位 px　设计 / 导出　　上限 {report['tolerance_px']:g}", "#a2bad0"
    )
    for k, letter in enumerate(NAMES):
        label(207 + 190 * k, 86, "基准 " + letter)
    for j, name in enumerate(AXES):
        y = 104 + 57 * j
        label(30, y + 30, LABELS[name] + "视")
        for r in report["projections"]:
            if r["view"] != name:
                continue
            x = 121 + r["datum"] * 190
            bad = r["exceeded"] or r["camera_exceeded"]
            color = "#fbb889" if bad else "#8fe6d5"
            bg = "#472d29" if bad else "#183330"
            text.append(
                f'<rect x="{x}" y="{y}" width="183" height="48" rx="6" fill="{bg}"/>'
            )

            def fmt(n):
                return f"{n:.3f}" if n < 1000 else f"{n:.1e}"

            msg = fmt(r["error_px"]) + " / " + fmt(r["camera_error_px"])
            label(x + 12, y + 30, ("! " if bad else "") + msg, color, 15)
    label(
        30, 482, "! 表示投影超限。镜像、位移、尺寸偏差须另看差异清单。", "#abc1d6", 17
    )
    return "".join(text) + "</g></svg>"


def _rows(out):
    rows = []

    def add(name, first, second, limit, bad):
        rows.append(
            {
                "复核项": name,
                "偏差一": first,
                "偏差二": second,
                "上限": limit,
                "结果": "超限" if bad else "在限",
            }
        )

    for i, n in enumerate(out["offset_mm"]):
        add(NAMES[i] + " 位移 mm", n, "—", out["tolerance_mm"], n > out["tolerance_mm"])
    for line in out["baselines"]:
        add(
            line["pair"] + " 基线 mm",
            line["delta_mm"],
            "—",
            out["tolerance_mm"],
            line["exceeded"],
        )
    for row in out["projections"]:
        add(
            LABELS[row["view"]] + "视 " + row["point"] + " px",
            row["error_px"],
            row["camera_error_px"],
            out["tolerance_px"],
            row["exceeded"] or row["camera_exceeded"],
        )
    if out["geometry"]:
        for row in out["geometry"]["checks"]:
            add(
                row["name"] + " mm",
                row["step_delta_mm"],
                row["mesh_delta_mm"],
                row["limit_mm"],
                row["exceeded"],
            )
            if abs(row["step_to_mesh_delta_mm"]) > row["limit_mm"]:
                add(
                    row["name"] + " 阶段差 mm",
                    row["step_to_mesh_delta_mm"],
                    "—",
                    row["limit_mm"],
                    True,
                )
    return sorted(rows, key=lambda r: r["结果"] != "超限")


def run(ctx, d):
    source = d.get("geometry", EXTERNAL)
    geometry = None
    if source != EXTERNAL:
        from .datum_geometry import inspect_pair

        geometry = inspect_pair(ctx, source)
        geometry.update(
            anchor_fractions=FRACTIONS,
            step_anchors_mm=_anchors(geometry["step_bounds_mm"]),
            mesh_anchors_mm=_anchors(geometry["mesh_bounds_mm"]),
        )
    raw = d.get("observed")
    if raw is None:
        dump(ctx, "view-template.json", _template(ctx, geometry))
        if geometry:
            dump(ctx, "geometry-readback.json", geometry)
        return result(
            "标定表已生成 · 尚未复核",
            warnings=[
                "请填入图纸代号、四点坐标或尺寸公差、正交标定与实测像素。只上传原始标记图时请先删除 points_px。"
            ],
            state="template",
            manufacturing_approved=False,
        )
    out = _audit(
        ctx, raw, geometry, real(d["tol"], 0.00001, 0.25), real(d["pixels"], 0.0001, 50)
    )
    (ctx.out / ("input.zip" if out["frames"] else "input.json")).write_bytes(raw)
    dump(ctx, "datum-audit.json", out)
    (ctx.out / "residuals.svg").write_text(_diagram(out), encoding="utf-8")
    warnings = list(out["issues"])
    recovered = out["pixel_readback"]
    if recovered["inconsistent_axes"]:
        warnings.append(
            "六视图反求区间互斥，请重查标定或单视图漂移 · "
            + "、".join(recovered["inconsistent_axes"])
        )
    elif recovered["mirror_suspected"]:
        warnings.append("实测像素反求的四点有向体积反号，请核对镜像。")
    else:
        warnings.append("已反求四点三维坐标。受像素取整与标定精度限制，不能替代量具。")
    if geometry:
        warnings.append(
            "四个虚拟基准按包围盒比例确定。几何列依次为 STEP、GLB 相对标称值的偏差。对称零件需另核方向。"
        )
    else:
        warnings.append("独立测点模式未检查 STEP 或 GLB。")
    warnings.append(
        "投影列依次为实测像素相对设计、导出坐标的误差。仅供复核，不构成制造批准。"
    )
    count = out["failed_projections"]
    status = f"{count} / 24 个投影点超限" if count else "24 个投影点在限"
    return result(
        ("已拦截" if out["state"] == "blocked" else "待人工复核") + " · " + status,
        _rows(out),
        warnings,
        **{
            k: out[k]
            for k in (
                "state",
                "mirrored",
                "translated",
                "failed_dimensions",
                "failed_projections",
                "max_error_px",
                "max_camera_error_px",
                "input_sha256",
                "input_kind",
                "manufacturing_approved",
            )
        },
    )
