"""Synthetic nominal sizes are fixed here, independently of the scale evaluator."""

import hashlib
import io
import json

import pytest

from frametrace.geometry_next import scale_review as scale
from frametrace.geometry_next.drawing import demo
from frametrace.production import defaults
from frametrace.studio_ops import x209
from frametrace.workbench import execute

# mm tolerance 0.05. Explicit expected axis flags, no expected value derived by the app.
# (id, drawing lengths, scene readings, decision, failing or pending axis)
CASES = [
    ("P01", "2in 80mm 5mm", "50.8mm 8cm 5000um", "within_limit", ""),
    ("P02", "36mm 1in 3cm", "0.036m 25.4mm 30mm", "within_limit", ""),
    ("P03", "2英寸 25毫米 5厘米", "5.08cm 25000μm 50mm", "within_limit", ""),
    ("P04", "0.7in 1.5in 90mm", "17.78mm 38.1mm 90.05mm", "within_limit", ""),
    ("P05", "400mm 32mm 14mm", "399.95mm 32.01mm 13.97mm", "within_limit", ""),
    ("P06", "6in 400mm 5in", "152.4mm 0.4m 12.7cm", "within_limit", ""),
    ("P07", "8cm 25.4mm 12000um", "80mm 1inch 12mm", "within_limit", ""),
    ("P08", "125mm 400mm 3in", "125.050001mm 400mm 76.2mm", "blocked", "X"),
    ("P09", "140mm 7in 18mm", "14cm 177.74mm 18mm", "blocked", "Y"),
    ("P10", "100mm 40mm 1in", "100mm 40mm 25.349999mm", "blocked", "Z"),
    ("P11", "75mm 50mm 3mm", "75m 50m 3m", "blocked", "XYZ"),
    ("P12", "7mm 1in 8cm", "7in 1mm 80mm", "blocked", "XY"),
    ("P13", "600mm 50cm 10cm", "0.6m 0.5m 0.101m", "blocked", "Z"),
    ("P14", "14in 2m 0.5in", "35.56cm 201cm 12700um", "blocked", "Y"),
    ("P15", "1in 300mm 100mm", "25mm 30cm 10cm", "blocked", "X"),
    ("P16", "45mm 14mm 3mm", "45 14mm 3mm", "review", "X"),
    ("P17", "22mm 33? 44mm", "22mm 33mm 44mm", "review", "Y"),
    ("P18", "9mm 7mm 5mm", "9mm 7mm", "review", "Z"),
    ("P19", "40mm 50mm 8mm", "40mm 50mm 80px", "review", "Z"),
    ("P20", "18mm 36mm 43mm", "0mm 36mm 43mm", "review", "X"),
]


def rows(nominal, scene):
    return [
        {"轴": axis, "图纸": x, "场景": y}
        for axis, x, y in zip("XYZ", nominal.split(), scene.split())
    ]


def request(nominal="50mm 25mm 12mm", scene="50mm 25mm 12mm"):
    return {"mode": scale.SCENE, "tol": 0.05, "axes": rows(nominal, scene)}


@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_reference_part(case, fake_ctx):
    _, nominal, scene, status, axes = case
    r = x209.run(fake_ctx, request(nominal, scene))["data"]
    assert r["state"] == status and r["ok"] == (status == "within_limit")
    assert "".join(r["failed"] or r["pending"]) == axes
    assert not r["manufacturing_approved"] and not r["delivery_approved"]


def calibrated():
    d = request()
    d["mode"] = scale.CAMERA
    for row, view, px in zip(d["axes"], ["俯视", "俯视", "正视"], [500, 250, 120]):
        row.update({"视图": view, "显示px": px, "标尺": "1 in", "标尺px": "254"})
    return d


def test_camera_only_y_axis_over():
    d = calibrated()
    assert scale.audit(d)["ok"]
    d["axes"][1]["显示px"] = 253
    res = scale.audit(d)
    assert res["failed"] == ["Y"] and not res["ok"]
    r = res["rows"][1]
    assert r["原尺寸 mm"] == 25 and r["显示 mm"] == 25.3
    assert r["显示差 mm"] == 0.3 and r["场景差 mm"] == 0


@pytest.mark.parametrize(
    "problem",
    ["absent", "unknown", "photo", "one_view", "conflict", "wrong_mode", "duplicate"],
)
def test_unresolved_scale_is_review(problem):
    d = calibrated()
    if problem == "absent":
        d["axes"][0]["标尺px"] = ""
    elif problem == "unknown":
        d["mode"] = scale.UNKNOWN
    elif problem == "photo":
        from PIL import Image

        f = io.BytesIO()
        Image.new("RGB", (128, 96), "white").save(f, format="PNG")
        d.update(observed=f.getvalue(), observed_name="no-scale.png")
    elif problem == "one_view":
        d["axes"][2]["视图"] = "俯视"
    elif problem == "conflict":
        d["axes"][1].update({"标尺": "2in", "显示px": 125})
    elif problem == "wrong_mode":
        d["mode"] = scale.SCENE
    else:
        d["axes"][1]["轴"] = "X"
    r = scale.audit(d)
    assert not r["ok"] and r["issues"] and r["state"] == "review"


def pdf(text):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=400, height=300)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    body = DecodedStreamObject()
    body.set_data(
        b"BT /F1 12 Tf 30 280 Td 16 TL "
        + b" T* ".join(b"(" + s + b") Tj" for s in text)
        + b" ET"
    )
    page[NameObject("/Contents")] = body
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def source(name, raw, scene):
    d = request("", scene)
    d["axes"] = [{"轴": a, "场景": s} for a, s in zip("XYZ", scene.split())]
    return dict(d, observed=raw, observed_name=name)


def test_pdf_anchors_and_conflicts():
    readings = [b"X=2 in", b"Y: 25.4 mm", b"Z=30 mm"]
    d = source("three.pdf", pdf(readings), "50.8mm 1in 3cm")
    r = scale.audit(d)
    assert r["ok"] and r["source"]["page_line"] == {
        "X": [1, 1],
        "Y": [1, 2],
        "Z": [1, 3],
    }
    d["axes"][2]["图纸"] = "40mm"
    assert scale.audit(d)["state"] == "review"
    d["axes"][2].pop("图纸")
    for bad in (readings + [b"Z=5 mm"], readings[:2], readings + [b"scale 1:2"]):
        assert scale.audit(dict(d, observed=pdf(bad)))["state"] == "review"


def test_dxf_real_workshop(dbctx):
    raw = demo()
    d = source("plate.dxf", raw, "105mm 65mm 12.06mm")
    d["tol"] = 0.1
    files = {"observed": (d.pop("observed_name"), d.pop("observed"))}
    saved = execute(dbctx.store, dbctx.pid, 1, "x209", d, files, {"x209": x209})
    result = saved["result"]
    assert result["data"]["state"] == "blocked" and result["data"]["failed"] == ["Z"]
    assert saved["files"][0]["name"] == "scale-review.json"
    path = dbctx.store.root / dbctx.pid / "studio" / saved["rid"] / "scale-review.json"
    doc = json.loads(path.read_text())
    assert doc["source"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert doc["rows"] == result["rows"] and doc["rows"][2]["限值 mm"] == 0.05
    assert scale.audit(source("plate.dxf", raw, "105mm 65mm 12mm"))["ok"]
    for bad in (raw.replace(b"1:1", b"1:2"), raw.replace(b"$INSUNITS", b"$BADUNITS")):
        assert (
            scale.audit(source("unknown.dxf", bad, "105mm 65mm 12mm"))["state"]
            == "review"
        )


def test_step_single_box(tmp_path):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    from frametrace import cad
    from frametrace import cad_kernel as k

    file = tmp_path / "box.step"
    with cad._LOCK:
        w = k.STEPControl_Writer()
        assert (
            w.Transfer(
                BRepPrimAPI_MakeBox(50.8, 25.4, 12.7).Shape(), k.STEPControl_AsIs
            )
            == k.IFSelect_RetDone
        )
        assert w.Write(str(file)) == k.IFSelect_RetDone
    d = source("box.step", file.read_bytes(), "2in 1in 12.7mm")
    r = scale.audit(d)
    assert r["ok"] and r["source"]["unit"] == "millimetre"
    d["axes"][0]["场景"] = "1in"
    r = scale.audit(d)
    assert r["failed"] == ["X"] and r["factors"] == {"X": 2, "Y": 1, "Z": 1}
    assert scale.audit(dict(d, observed=b"broken"))["state"] == "review"


def test_marker_mode_keeps_original_upload_requirement(fake_ctx):
    with pytest.raises(ValueError, match="上传"):
        x209.run(fake_ctx, defaults(x209.SPEC))


def test_nominal_in_limit_but_camera_and_scene_disagree():
    d = calibrated()
    d["axes"][0].update({"场景": "49.95mm", "显示px": "500.5"})
    r = scale.audit(d)
    assert r["failed"] == ["X"] and r["rows"][0]["投影对场景差 mm"] == 0.1


def test_markers_legacy_mode(fake_ctx, monkeypatch):
    frames = [{"A": {"xyz": [0, 0, 0], "q": [0, 0, 0, 1]}}]
    monkeypatch.setattr(
        x209, "loaded", lambda ctx: (None, {"frames": frames}, {"id": "sample"})
    )
    pts = [[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]]
    for expected in (0, 1):
        src = json.dumps({"markers": [{"A": pts}]}).encode()
        r = x209.run(fake_ctx, {"tol": 0.001, "observed": src})["data"]
        assert r["failed"] == expected
        pts[1][0] = -10


def test_restore_scene_units_and_reexport_from_recipe(dbctx):
    """Keep the first STEP as reference even when a later export is self-consistent."""
    from frametrace.studio_ops import n033, n034, n035
    from frametrace.workbench import checked

    ops = {"n033": n033, "n034": n034, "n035": n035, "x209": x209}

    def workshop(op, values, files=None):
        return execute(dbctx.store, dbctx.pid, 1, op, values, files or {}, ops)

    def export(params):
        recipe = workshop("n033", params)
        model = workshop("n034", {})
        readback = workshop("n035", {})["result"]["data"]
        assert readback["passed"] and not readback["manufacturing_approved"]
        return recipe, model

    def inspect(model, z_unit):
        raw = checked(dbctx.store, model, "part.glb").read_bytes()
        position = n034.read_glb(raw)[0]["accessors"][0]
        sizes = [
            round((b - a) * 1000, 4)
            for a, b in zip(position["min"], position["max"], strict=True)
        ]
        values = source(
            "part.step", trusted, f"{sizes[0]}mm {sizes[1]}mm {sizes[2]}{z_unit}"
        )
        files = {"observed": (values.pop("observed_name"), values.pop("observed"))}
        row = workshop("x209", values, files)
        review = json.loads(checked(dbctx.store, row, "scale-review.json").read_bytes())
        assert review["source"]["sha256"] == hashlib.sha256(trusted).hexdigest()
        assert [r["原尺寸 mm"] for r in review["rows"]] == pytest.approx([160, 100, 6])
        assert not review["manufacturing_approved"] and not review["delivery_approved"]
        return row, review

    recipe, baseline = export({"family": "panel"})
    trusted = checked(dbctx.store, baseline, "part.step").read_bytes()
    first, nominal = inspect(baseline, "mm")
    assert nominal["state"] == "within_limit" and nominal["ok"]
    unit_error, wrong = inspect(baseline, "cm")
    assert wrong["state"] == "blocked" and wrong["failed"] == ["Z"]
    assert wrong["rows"][2]["场景差 mm"] == pytest.approx(54)
    assert wrong["factors"]["Z"] == pytest.approx(0.1)
    _, scaled = export({"family": "panel", "edits": {"thickness": 60}})
    scaled_error, mismatch = inspect(scaled, "mm")
    assert mismatch["state"] == "blocked" and mismatch["failed"] == ["Z"]
    assert not wrong["ok"] and not mismatch["ok"]

    # Rebuild the original geometry from stored inputs, not the latest failed export.
    _, restored = export(recipe["inputs"])
    final, recovered = inspect(restored, "mm")
    assert len({r["rid"] for r in (baseline, scaled, restored)}) == 3
    assert len({r["rid"] for r in (first, unit_error, scaled_error, final)}) == 4
    assert recovered == nominal
    assert checked(dbctx.store, baseline, "part.step").read_bytes() == trusted
    for row, original in (
        (first, nominal),
        (unit_error, wrong),
        (scaled_error, mismatch),
    ):
        path = checked(dbctx.store, row, "scale-review.json")
        assert json.loads(path.read_bytes()) == original
