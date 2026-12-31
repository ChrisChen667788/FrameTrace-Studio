"""Scale evidence for x209. Never change geometry or issue delivery approval."""

from __future__ import annotations

import hashlib
import io
import re
import tempfile
from decimal import Decimal
from pathlib import Path

from ..advisor.plant import plant_scale
from ..production import dump, real, result
from ..studio_ops.v200 import need

SCENE = "图纸尺寸与场景"
CAMERA = "相机标尺 · 正交或已校正的同平面"
UNKNOWN = "相机标尺 · 透视或比例未知"
GRID = [
    {
        "轴": a,
        "图纸": "",
        "场景": "",
        "视图": "",
        "显示px": "",
        "标尺": "",
        "标尺px": "",
    }
    for a in "XYZ"
]
ALIASES = {
    "英寸": "in",
    "inch": "in",
    '"': "in",
    "″": "in",
    "米": "m",
    "厘米": "cm",
    "毫米": "mm",
    "微米": "um",
    "µm": "um",
}
UNITS = {
    u: Decimal(v)
    for u, v in {
        "mm": "1",
        "in": "25.4",
        "m": "1000",
        "cm": "10",
        "um": ".001",
        "μm": ".001",
    }.items()
}


def _quantity(value, pixels=False):
    m = re.fullmatch(
        r"([0-9]{1,9}(?:\.[0-9]{1,9})?)\s*([^\s0-9]{0,5})", str(value).strip()
    )
    if m:
        amount, unit = Decimal(m[1]), m[2].lower()
        unit = ALIASES.get(unit, unit)
        if 0 < amount <= 10**9:
            if pixels:
                return amount if unit in ("", "px") else None
            if unit in UNITS:
                mm = amount * UNITS[unit]
                return mm if Decimal("1e-9") <= mm <= Decimal("1e9") else None
    return None


def _pdf(raw):
    from pypdf import PdfReader

    pdf = PdfReader(io.BytesIO(raw))
    need(not pdf.is_encrypted and 1 <= len(pdf.pages) <= 20)
    refs, lines = {}, {}
    for n, page in enumerate(pdf.pages, 1):
        text = (page.extract_text() or "").strip()
        need(0 < len(text) <= 100000)
        for i, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            match = re.fullmatch(
                r"([XYZ])\s*[:：=]\s*(.{1,40})", line.strip(), re.IGNORECASE
            )
            need(match and match[1].upper() not in refs)
            axis = match[1].upper()
            refs[axis], lines[axis] = match[2], [n, i]
    return refs, {"page_line": lines}


def _dxf(raw):
    from .drawing import decode

    model, lines = decode(raw)
    points = model["outline"]
    sizes = [max(col) - min(col) for col in zip(*points)]
    sizes.append(model["header"]["thickness"])
    return _bounds(sizes), {
        "unit": "mm",
        "scale": "1:1",
        "lines": lines["outline"],
        "thickness_line": lines["thickness"],
        "thickness_tol": model["header"]["thickness_tol"],
    }


def _bounds(sizes):
    need(len(sizes) == 3 and all(0 < v <= 1e6 for v in sizes))
    return {axis: f"{v:.9f} mm" for axis, v in zip("XYZ", sizes)}


def _step(raw):
    from OCP.collections import Sequence_TCollection_AsciiString as Sequence

    from .. import cad
    from .. import cad_kernel as k

    need(
        raw.lstrip().startswith(b"ISO-10303-21;")
        and raw.rstrip().endswith(b"END-ISO-10303-21;")
    )
    need(
        not re.search(
            rb"EXTERNAL_SOURCE|DOCUMENT_FILE|REFERENCE\s*;", raw, re.IGNORECASE
        )
    )
    with cad._LOCK, tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "model.step"
        file.write_bytes(raw)
        reader = k.STEPControl_Reader()
        need(reader.ReadFile(str(file)) == k.IFSelect_RetDone)
        lengths = Sequence()
        reader.FileUnits(lengths, Sequence(), Sequence())
        need(lengths.Length() == 1 and reader.SystemLengthUnit() == 1)
        unit = lengths.Value(1).ToCString().lower()
        need(unit in {"millimetre", "metre", "centimetre", "inch"})
        need(reader.NbRootsForTransfer() == 1 and reader.TransferRoots() == 1)
        shape = reader.OneShape()
        need(k.BRepCheck_Analyzer(shape).IsValid())
        solids = k.TopExp_Explorer(shape, k.TopAbs_SOLID)
        need(solids.More())
        solid = solids.Current()
        solids.Next()
        need(
            not solids.More()
            and sum(1 for _ in k._faces(shape)) == sum(1 for _ in k._faces(solid))
        )
        box = k._bounds(solid)
        return _bounds([box[i + 3] - box[i] for i in range(3)]), {
            "unit": unit,
            "bounds_mm": box,
        }


def _reference(raw, name):
    if raw is None:
        return {}, {"format": "manual"}, []
    suffix = Path(name).suffix.lower()
    meta = {"sha256": hashlib.sha256(raw).hexdigest(), "format": suffix[1:]}
    reader = {".pdf": _pdf, ".step": _step, ".stp": _step, ".dxf": _dxf}.get(suffix)
    if not reader:
        return {}, meta, ["照片或未知文件缺少可独立核验的三轴基准，请另附标注或图纸。"]
    try:
        need(0 < len(raw) <= 6_000_000)
        refs, source = reader(raw)
        return refs, meta | source, []
    except Exception:  # noqa: BLE001 - Treat any native parser failure as unresolved.
        # Never fall back to manual dimensions if a supplied source failed.
        return {}, meta, ["图源单位、比例、实体或三轴标注无法明确识别，请检查原件。"]


def audit(data):
    mode = data["mode"]
    need(mode in (SCENE, CAMERA, UNKNOWN))
    tol = Decimal(str(real(data["tol"], 0.00001, 0.25)))
    entries = data["axes"]
    need(type(entries) is list and len(entries) <= 3, "每轴一行，最多三行")
    refs, source, issues = _reference(
        data.get("observed"), data.get("observed_name", "")
    )
    indexed = {}
    for entry in entries:
        need(type(entry) is dict and set(entry) <= set(GRID[0]), "请按表格填写三轴")
        need(
            all(
                type(v) in (int, float, str) and len(str(v)) <= 60
                for v in entry.values()
            )
        )
        key = str(entry.get("轴", "")).strip().upper()
        if key not in ("X", "Y", "Z") or key in indexed:
            issues.append("轴名重复或无效，请各填一行 X、Y、Z")
            continue
        indexed[key] = entry
    if mode == UNKNOWN:
        issues.append("待补同平面标尺和视图校正，不能从普通透视图推算深度。")
    views = {}
    rows, failed, pending, factors = [], [], [], {}
    checks = []
    for axis in "XYZ":
        row = indexed.get(axis, {})
        manual = str(row.get("图纸", "")).strip()
        label = refs.get(axis, "") if source["format"] != "manual" else manual
        drawing = _quantity(label)
        model = _quantity(row.get("场景"))
        errors = []
        if drawing is None or model is None:
            errors.append("缺尺寸或单位未知")
        if (
            manual
            and label != manual
            and (drawing is None or drawing != _quantity(manual))
        ):
            errors.append("手录值与原件冲突")
        distance, factor, display, delta = None, None, None, None
        limit = (
            min(tol, Decimal(str(source["thickness_tol"])))
            if axis == "Z" and "thickness_tol" in source
            else tol
        )
        if model is not None and drawing is not None:
            distance, factor = model - drawing, drawing / model
            factors[axis] = float(factor)
            checks.append(
                {
                    "axis": axis,
                    "drawing": float(drawing),
                    "model": float(model),
                    "unit": "mm",
                }
            )
        if mode == CAMERA:
            view = str(row.get("视图", "")).strip()
            px, reference, ref_px = (
                _quantity(row.get("显示px"), True),
                _quantity(row.get("标尺")),
                _quantity(row.get("标尺px"), True),
            )
            if not (view and px and reference and ref_px):
                errors.append("缺视图或同平面标尺")
            else:
                calibration = reference / ref_px
                view_key = view.casefold()
                if view_key in views and views[view_key] != calibration:
                    errors.append("同视图标尺冲突")
                views[view_key] = calibration
                display = px * reference / ref_px
                if drawing is not None:
                    delta = display - drawing
        elif mode == SCENE and any(
            str(row.get(k, "")).strip() for k in ("显示px", "标尺", "标尺px", "视图")
        ):
            errors.append("含像素数据，请切换相机标尺")
        elif mode == UNKNOWN:
            errors.append("投影比例未知")
        if errors:
            pending.append(axis)
            issues.extend(f"{axis} · {reason}" for reason in errors)
        camera_delta = (
            display - model if display is not None and model is not None else None
        )
        if any(
            abs(d) > limit for d in (distance, delta, camera_delta) if d is not None
        ):
            failed.append(axis)
        rows.append(
            {
                "轴": axis,
                "状态": "超限" if axis in failed else "待复核" if errors else "在限",
                "图纸原值": label or "—",
                "场景原值": row.get("场景") or "—",
                "原尺寸 mm": float(drawing) if drawing else None,
                "场景 mm": float(model) if model else None,
                "场景差 mm": float(distance) if distance is not None else None,
                "校正倍率": factors.get(axis),
                "视图": row.get("视图") or "—",
                "显示 mm": float(display) if display else None,
                "显示差 mm": float(delta) if delta is not None else None,
                "投影对场景差 mm": float(camera_delta)
                if camera_delta is not None
                else None,
                "限值 mm": float(limit),
            }
        )
    if mode == CAMERA and len(views) < 2:
        for r in rows:
            if r["状态"] == "在限":
                r["状态"] = "待复核"
                pending.append(r["轴"])
        issues.append("单一平面不能验证三轴，请补充另一正交视图。")
    # Reuse the advisor contract without rounding decimal limits for the actual decision.
    check = (
        plant_scale(
            {"model_unit": "mm", "tolerance_mm": float(tol), "baselines": checks}
        )
        if checks
        else None
    )
    if check and not check["ok"] and not pending and not failed:
        issues.append("与场景复核结果不一致，请检查数值精度。")
    if failed:
        issues.append(
            "、".join(failed) + " 轴超限，停用当前导出件并核对场景单位及局部变换。"
        )
    state = "blocked" if failed else "review" if issues or pending else "within_limit"
    return {
        "state": state,
        "ok": state == "within_limit",
        "scope": mode,
        "source": source,
        "scale_spread": max(factors.values()) - min(factors.values())
        if len(factors) == 3
        else None,
        "tolerance_mm": float(tol),
        "axes": entries,
        "rows": rows,
        "factors": factors,
        "failed": failed,
        "pending": pending,
        "issues": issues,
        "manufacturing_approved": False,
        "delivery_approved": False,
    }


def run(ctx, data):
    report = audit(data)
    dump(ctx, "scale-review.json", report)
    text = {
        "blocked": "超限 · 请隔离导出件",
        "review": "待复核",
        "within_limit": "三轴在限",
    }[report["state"]]
    warnings = report["issues"] + [
        "仅核对给定标长与同平面投影，不替代计量、制造或交付签认。"
    ]
    return result(
        f"{data['mode']} · {text}",
        report["rows"],
        warnings,
        **{k: v for k, v in report.items() if k != "rows"},
    )
