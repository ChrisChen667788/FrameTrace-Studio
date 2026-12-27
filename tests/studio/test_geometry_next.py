from copy import deepcopy
import io, zipfile
import pytest
from frametrace.production import defaults
from frametrace.geometry_next.drawing import decode, demo
from frametrace.studio_ops import (
    n033,
    n034,
    n035,
    n037,
    n038,
    x201,
    x202,
    x203,
    x204,
    x205,
    x206,
    x207,
    x208,
)
from frametrace.workbench import execute


@pytest.fixture
def pipeline(fake_ctx):
    state = {}
    fake_ctx.latest = state.get
    fake_ctx.file = lambda k, n: fake_ctx.out / n

    def run(m, **params):
        key = m.__name__.split(".")[-1]
        state[key] = r = m.run(fake_ctx, deepcopy(defaults(m.SPEC)) | params)
        return r["data"]

    return run


def test_real_store(dbctx):
    modules = [x201, x202, x203, x204, x205, n037, n038, x206, x207]
    ops = {m.__name__.split(".")[-1]: m for m in modules}
    results = {}
    for key, m in ops.items():
        opts = (
            dict(reason="demo-only", candidate=results["x201"]["id"], release=True)
            if m == x202
            else {}
        )
        r = execute(dbctx.store, dbctx.pid, 1, key, opts, {}, ops)
        results[key] = r["result"]["data"]
    assert results["x207"]["clear"] and results["x205"]["all_within"]
    assert not results["x205"]["manufacturing_approved"]


@pytest.mark.parametrize(
    "src,dst",
    [
        ("1:1", "1:2"),
        ("通孔", ""),
        ("深4±0.1", "深12±0.1"),
        ("H7 ±0.02", "H7"),
        ("第一角法", "未知"),
        ("Ø14", "Ø15"),
        ("CIRCLE", "ARC"),
        ("LEADER", "TEXT"),
        ("单位 mm", "单位 in"),
        ("70\n1\n10", "70\n0\n10"),
        ("第一角法", ""),
        ("FL-105", ""),
    ],
)
def test_unknowns_block(src, dst):
    with pytest.raises(ValueError):
        decode(demo().replace(src.encode(), dst.encode()))


def test_signoff(pipeline):
    r = pipeline(x201)
    with pytest.raises(ValueError):
        pipeline(x202, candidate=r["id"], reason="review", reviewer=r["operator"])
    signed = dict(candidate=r["id"], reason="review", release=True)
    second = deepcopy(r["model"])
    second["features"][0]["depth"] = 4
    assert not pipeline(x202, **signed, second=second)["approved"]
    with pytest.raises(ValueError):
        pipeline(x203)
    assert pipeline(x202, **signed)["approved"]
    s = pipeline(x203)
    assert len(s["measurements"]) == 3
    assert s["measurements"][1]["z"] == pytest.approx(8)
    pipeline(x201, operator="other")
    with pytest.raises(ValueError):
        pipeline(x203)


def test_probes(pipeline):
    r = pipeline(x201)
    pipeline(x202, candidate=r["id"], reason="demo", release=True)
    pipeline(x203)
    pipeline(x204)
    data = x205.sample()
    data["H01"]["top"] = 12.049
    result = pipeline(x205, rings=data)
    assert result["report"][0]["verdict"]["depth"] == "uncertain"
    for v in data["H02"]["rings"][1]:
        v[0] += 0.2
    assert pipeline(x205, rings=data)["report"][1]["verdict"]["position"] == "fail"
    data["H01"]["rings"][0] = [[1, 1, 1]] * 4
    with pytest.raises(ValueError):
        pipeline(x205, rings=data)


@pytest.mark.parametrize(
    "family", ["panel", "flange", "shaft", "mount", "gasket", "rail", "sleeve"]
)
def test_roundtrip_families(pipeline, family):
    r = pipeline(n033, family=family)
    pipeline(n034)
    pipeline(n035)
    assert len(pipeline(x204, source="参数树零件")["features"]) == len(r["features"])


def test_multi_step(pipeline, fake_ctx):
    pipeline(n037)
    pipeline(n038)
    data = pipeline(x206)
    assert len(data["manifest"]) == 3
    source = (fake_ctx.out / "parts.step").read_bytes()
    assert not pipeline(x206, source=source, source_name="parts.step")["demo"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name in ("body-01.step", "body-02.step", "body-03.step"):
            z.write(fake_ctx.out / name, name)
    m = [r | dict(file="body-0%d.step" % i, solid=1) for i, r in enumerate(x206.MAP, 1)]
    assert (
        len(
            pipeline(x206, source=buf.getvalue(), source_name="batch.zip", mapping=m)[
                "manifest"
            ]
        )
        == 3
    )
    with pytest.raises(ValueError):
        pipeline(x206, mapping=x206.MAP[:2])
    pipeline(n038, explode=50)
    with pytest.raises(ValueError):
        pipeline(x207)
    pipeline(x206)
    with pytest.raises(ValueError):
        pipeline(x207)


def test_unseen_hit_and_budget():
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
    from frametrace import cad

    with cad._LOCK:
        parts = [
            n037.BOM[0],
            n037.BOM[1]
            | dict(
                joint="slider", axis="x", drive=120, limits=[0, 120], offset=[-31, 0, 0]
            ),
        ]
        shapes = {k: BRepPrimAPI_MakeSphere(1).Shape() for k in ["A01", "B02"]}
        rows, _ = x207.sweep(parts, shapes, 0, 14, 60)
        assert rows[0]["status"] == "hit" and rows[0]["witness"][0]["volume_mm3"] > 0
        rows, _ = x207.sweep(parts, shapes, 0, 14, 1)
        assert rows[0]["status"] == "uncertain" and rows[0]["unknown"]
        parts[1]["offset"] = [-31, 2, 0]
        rows, _ = x207.sweep(parts, shapes, 0, 5, 60)
        assert rows[0]["status"] == "uncertain"
        parts[1]["offset"] = [-31, 5, 0]
        rows, _ = x207.sweep(parts, shapes, 0, 14, 60)
        assert rows[0]["status"] == "clear"


def test_swapped_axes():
    p = [[[0, 0, 0], [10, 0, 0], [0, 0, 10], [0, 10, 0]]]
    rows = x208.verify(
        [{"p": p[0]}], [{"p": dict(xyz=[0, 0, 0], q=[0, 0, 0, 1])}], 0.01
    )
    assert rows[0]["mirror"] and rows[0]["axis_mismatch"] and not rows[0]["passed"]


def test_fiducial_and_obstruction(pipeline):
    from frametrace.studio_ops import n042, x210

    pipeline(n042)
    assert pipeline(x210)["passed"]
    assert not pipeline(x210, blind=[[0, 0, 900, 900]])["passed"]
    with pytest.raises(ValueError):
        pipeline(x210, center=[400, 600])
    assert x210.correct([[0, 2], [10, 22]], 5) == 12
    with pytest.raises(ValueError):
        x210.correct([[0, 2], [10, 22]], 11)


@pytest.mark.parametrize(
    "family", ["flange", "panel", "rail", "sleeve", "shaft", "mount", "gasket"]
)
def test_public_shapes(family, tmp_path):
    from frametrace.studio_ops import n044

    f, b = n033.design(family, n033.FAMILIES[family])
    approved = {"features": f, "bounds": b}
    path = tmp_path / "test.glb"
    n044.rebuild(path, approved)
    raw = path.read_bytes()
    n044.audit(raw)
    n044.audit(raw, approved)
    fake = dict(features=[dict(internal=True)], bounds=[-100, -50, 0, 100, 50, 66])
    with pytest.raises(ValueError):
        n044.audit(raw, fake)


def test_shell_unknown_bytes(tmp_path):
    import struct
    from frametrace.studio_ops import n044

    f, b = n033.design("panel", n033.FAMILIES["panel"])
    path = tmp_path / "test.glb"
    n044.rebuild(path, dict(features=f, bounds=b))
    raw = path.read_bytes()
    for name, value in [
        ("name", "SN-B007-99889"),
        ("font", "private-font.otf"),
        ("serial", "SN-test"),
        ("texture", "private-drawing.dxf"),
    ]:
        g, p = n034.read_glb(raw)
        g["materials"][0][name] = value
        n034.write_glb(path, g, p)
        with pytest.raises(ValueError):
            n044.audit(path.read_bytes())
    g, p = n034.read_glb(raw)
    g["materials"][0]["pbrMetallicRoughness"]["serial"] = "secret"
    n034.write_glb(path, g, p)
    with pytest.raises(ValueError):
        n044.audit(path.read_bytes())
    g, p = n034.read_glb(raw)
    for data in (p + b"MORE", b"data" + p[4:]):
        n034.write_glb(path, g, data)
        with pytest.raises(ValueError):
            n044.audit(path.read_bytes())
    extra = bytearray(raw + struct.pack("<I4s", 4, b"more") + b"test")
    struct.pack_into("<I", extra, 8, len(extra))
    with pytest.raises(ValueError):
        n044.audit(bytes(extra))


def test_review_provenance_and_csv(pipeline, fake_ctx):
    import csv
    from frametrace.studio_ops import n029, n030, n031, n032, n036

    a = pipeline(n029)
    b = pipeline(n030)
    c = pipeline(n031, reasons={"thickness": "T-01 / section A"})
    s = pipeline(n032, accept=True)
    item = s["fields"]["thickness"]
    assert item["reason"] == "T-01 / section A" and item["reason_scope"] == "field"
    assert (item["raw"], item["candidate"], item["review"]) == (
        a["raw"],
        b["id"],
        c["id"],
    )
    assert (
        item["operator"] != item["reviewer"] and item["signature"] and item["anchors"]
    )
    r = pipeline(n033, source="已签尺寸")
    pipeline(n034)
    st = pipeline(n035)
    obs = {
        v["id"]: {k: v[k] for k in ["x", "y", "d", "z", "depth"]} for v in r["features"]
    }
    limits = {i: dict.fromkeys(data, 0.01) for i, data in obs.items()}
    pipeline(n036, observed=obs, limits=limits, authority="T-01")
    with (fake_ctx.out / "inspection.csv").open() as src:
        rows = list(csv.DictReader(src))
    assert len(rows) == len(obs) * 5 and all(
        t["authority"] == "T-01" and t["source"] == s["id"] and t["step"] == st["step"]
        for t in rows
    )
    with pytest.raises(ValueError):
        pipeline(n036, observed=obs, limits=limits, authority="=42")
    c["fields"]["thickness"]["reason"] = "tampered"
    with pytest.raises(ValueError):
        pipeline(n032, accept=True)
