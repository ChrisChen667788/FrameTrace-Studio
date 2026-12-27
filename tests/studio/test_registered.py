"""Analytic DXF / independent re-entry / CMM / negative controls."""

import json
import math
from copy import deepcopy
from hashlib import sha256
from io import BytesIO

import pytest
from PIL import Image

from frametrace.geometry_next.curved import build, check_mesh
from frametrace.geometry_next.inspection import inspect, sample
from frametrace.geometry_next.multiview import DEMO_FIT, decode, demo
from frametrace.production import defaults
from frametrace.studio_ops import x212, x213, x214, x215
from frametrace.workbench import execute


def sha(raw):
    return sha256(raw).hexdigest()


@pytest.fixture
def flow(fake_ctx):
    state = {}
    fake_ctx.latest = state.get
    fake_ctx.file = lambda k, n: fake_ctx.out / n

    def run(m, **params):
        key = m.__name__.split(".")[-1]
        state[key] = res = m.run(fake_ctx, deepcopy(defaults(m.SPEC)) | params)
        return res["data"]

    return run


def test_store(dbctx):
    ops = {m.__name__.split(".")[-1]: m for m in [x212, x213, x214, x215]}

    def run(key, opts=None, files=None):
        return execute(dbctx.store, dbctx.pid, 1, key, opts or {}, files or {}, ops)[
            "result"
        ]["data"]

    a = run("x212")
    b = run("x213", {"candidate": a["id"], "basis": "demo", "approved": True})
    raw, cert, trace = sample(b, False)
    c = run(
        "x214",
        files={
            "csv": ("demo.csv", raw),
            "certificate": ("demo.json", cert),
            "trace": ("trace.json", json.dumps(trace).encode()),
        },
    )
    assert len(c["report"]) == 21 and c["within"] and not c["manufacturing_approved"]
    assert c["sample"] and c["certificate_authenticity"] == "unverified"
    assert run("x215")["metrics"]["missed"] == 0


def test_roundtrip(flow, fake_ctx):
    a = flow(x212)
    model = a["model"]
    assert len(model["features"]) == 5
    assert [h["depth"] for h in a["diameter_groups"][0]["features"]] == [16, 9, 6]
    assert [u["depth"] for u in model["features"]] == [16, 4, 9, 6, 5]
    assert a["dimensions"]["H01.D"]["upper_mm"] == 10.015
    assert len({a["lines"][h["id"]]["RIGHT"] for h in model["features"]}) == 5
    b = flow(x213, candidate=a["id"], basis="synthetic", approved=True)
    outer = 120 * 80 - (400 - 100 * math.pi) - 72 * math.pi
    expected = (
        outer * 16
        - (25 * (16 + 9 + 6) + 56 * 4) * math.pi
        - (12 * 26 + 36 * math.pi) * 5
    )
    assert b["report"]["volume_mm3"] == pytest.approx(expected, abs=1e-7)
    assert b["report"]["bounds_mm"] == pytest.approx([0, 0, 0, 120, 80, 16])
    assert len(b["proof"]["walls"]) == 18
    assert max(r["max_error_mm"] for r in b["proof"]["walls"]) < 1e-5
    assert b["proof"]["mesh"]["levels_mm"] == [0, 7, 10, 11, 12, 16]
    assert not b["proof"]["mesh"]["measurable"]
    assert len(b["proof"]["mesh"]["walls"]) == 18
    assert max(x["sag_mm"] for x in b["proof"]["mesh"]["walls"].values()) < 0.021
    assert all(x["triangles"] >= 2 for x in b["proof"]["mesh"]["walls"].values())
    with pytest.raises(ValueError):
        check_mesh(
            fake_ctx.out / "registered.glb", [1, 0, 0, 120, 80, 16], expected, [0, 16]
        )
    with pytest.raises(ValueError):
        check_mesh(
            fake_ctx.out / "registered.glb",
            [0, 0, 0, 120, 80, 16],
            expected,
            [0, 11.5, 16],
        )
    (fake_ctx.out / "registered.step").write_bytes(b"modified")
    with pytest.raises(ValueError):
        flow(x214)


@pytest.mark.parametrize(
    "source,target",
    [
        ("槽 38×12±0.03", "槽 37×12±0.03"),
        ("深9±0.05", "深6±0.05"),
        ("深9±0.05", "深9"),
        ("通孔", ""),
        ("1:1", "2:1"),
        ("第三角法", "第一角法"),
        ("Ø18±0.04", "Ø18"),
        ("Ø10 H7", "Ø10 H8"),
        ("Ø10 H7", "Ø10 H7±0.01"),
        ("RIGHT\n10\n155.0", "RIGHT\n10\n154.0"),
        ("FRONT\n10\n15.0", "FRONT\n10\n15.1"),
        ("20\n-38\n11\n25.0\n21\n-38", "20\n-36\n11\n25.0\n21\n-36"),
        ("CUT\n10\n46", "CUT\n10\n47"),
        ("PROFILE\n10\n110", "PROFILE\n10\n108"),
        ("PROFILE\n10\n110", "UNKNOWN\n10\n110"),
        ("CIRCLE", "SPLINE"),
        ("EOF", ""),
    ],
)
def test_inconsistent_view_rejected(source, target):
    raw = demo().replace(source.encode(), target.encode())
    assert raw != demo()
    with pytest.raises(ValueError):
        decode(raw, DEMO_FIT)


def test_ambiguous_fit():
    with pytest.raises(ValueError):
        decode(demo(), DEMO_FIT * 2)
    with pytest.raises(ValueError):
        decode(demo(), [DEMO_FIT[0] | {"above": 10}])
    with pytest.raises(ValueError):
        decode(demo(), [DEMO_FIT[0] | {"lower_um": 15}])


def test_concentric_order_blocked(fake_ctx):
    model, _ = decode(demo(), DEMO_FIT)
    model["features"][1].update(z=0, through=True, depth=16)
    with pytest.raises(ValueError, match="同轴"):
        build(fake_ctx, model)


def test_reentry(flow):
    a = flow(x212)
    params = {"candidate": a["id"], "basis": "synthetic", "approved": True}
    with pytest.raises(ValueError):
        flow(x213, **params, reviewer=a["operator"])
    second = deepcopy(defaults(x213.SPEC)["second"])
    second["profile"][0][2] += 0.1
    assert flow(x213, **params, second=second)["differences"] == ["/profile/0/2"]
    second = deepcopy(defaults(x213.SPEC)["second"])
    second["dimensions"]["H02.D"][1] += 0.01
    assert not flow(x213, **params, second=second)["approved"]
    with pytest.raises(ValueError):
        flow(x214)
    flow(x213, **params)
    flow(x212, operator="new")
    with pytest.raises(ValueError):
        flow(x214)


def test_scan_notes(flow, fake_ctx):
    bio = BytesIO()
    Image.new("RGB", (130, 90), "white").save(bio, "PNG")
    img = bio.getvalue()
    a = flow(x212, scan=img, registration=[5, 5, 125, 85])
    assert (fake_ctx.out / "plan-original.png").read_bytes() == img
    assert "data:image/png" in (fake_ctx.out / "three-views.html").read_text()
    with pytest.raises(ValueError):
        flow(x212, scan=img, registration=[5, 5, 110, 85])
    params = {"candidate": a["id"], "basis": "demo", "approved": True}
    n = {
        "candidate": a["id"],
        "elapsed_s": 32,
        "notes": [{"memo": "pin", "features": ["H03"], "block": True}],
    }
    assert not flow(x213, **params, notes=json.dumps(n).encode())["approved"]
    n["notes"][0]["block"] = False
    assert flow(x213, **params, notes=json.dumps(n).encode())["approved"]
    n["candidate"] = "previous"
    with pytest.raises(ValueError):
        flow(x213, **params, notes=json.dumps(n).encode())
    (fake_ctx.out / "plan-original.png").write_bytes(b"changed")
    with pytest.raises(ValueError):
        flow(x213, **params)


def test_no_demo_real(flow):
    raw = demo().replace(b"FT-MV101", b"TRIAL-01")
    with pytest.raises(ValueError):
        flow(x212, drawing=raw)
    a = flow(
        x212,
        drawing=raw,
        table=[DEMO_FIT[0] | {"source": "SYNTHETIC"}],
        position=dict(x212.POSITION, source="TEST", datum="SYNTHETIC"),
    )
    assert not a["sample"]
    b = flow(
        x213, candidate=a["id"], basis="test", approved=True, second=x213.record(a)
    )
    assert not b["sample"]
    with pytest.raises(ValueError):
        flow(x214)
    raw, cert, trace = sample(b, False)
    with pytest.raises(ValueError):
        flow(x214, csv=raw, certificate=cert, trace=json.dumps(trace).encode())


def test_measurement_integrity(flow):
    a = flow(x212)
    b = flow(x213, candidate=a["id"], basis="demo", approved=True)
    raw, cert, t = sample(b, False)
    assert b"10.0075" in raw
    for v, outcome in [
        (b"10.002", "within"),
        (b"10.001", "uncertain"),
        (b"9.998", "uncertain"),
        (b"10.019", "outside"),
        (b"9.997", "outside"),
    ]:
        changed = raw.replace(b"10.0075", v, 1)
        r = inspect(b, changed, cert, t | {"csv_sha256": sha(changed)})["H01.D"]
        assert float(r["expanded_mm"]) == pytest.approx(0.002)
        assert r["state"] == outcome
    for change in [
        {"approval": "bad"},
        {"datum": "B"},
        {"expires_at": t["measured_at"]},
        {"calibrated_at": t["expires_at"]},
        {"measured_at": "2025-05-02"},
        {"budgets": {}},
        {"step_sha256": "bad"},
    ]:
        with pytest.raises(ValueError):
            inspect(b, raw, cert, t | change)
    with pytest.raises(ValueError):
        inspect(b, raw, cert + b" ", t)
    with pytest.raises(ValueError):
        inspect(b, raw + b" ", cert, t)
    for bad in [
        raw.replace(b",mm,", b",um,"),
        raw.replace(b"10.0075", b"NaN"),
        raw.replace(b"DEMO-SERIAL", b"ALT"),
        raw + raw.splitlines(keepends=True)[1],
        b"\n".join(raw.splitlines()[:-1]),
    ]:
        with pytest.raises(ValueError):
            inspect(b, bad, cert, t | {"csv_sha256": sha(bad)})
    other = deepcopy(t)
    other["budgets"]["H01.D"]["independent"] = False
    with pytest.raises(ValueError):
        inspect(b, raw, cert, other)


def test_truth(flow):
    r = flow(x215)
    assert r["demo"] and r["metrics"]["count"] == 6 and r["metrics"]["correct"] == 1
    assert r["metrics"]["minutes_sum"] is None and r["metrics"]["false_accepts"] == 0
    assert sum(s["decision"] == "reject" for s in r["cases"]) == 5
    docs = dict(x215.members(x215.examples()))
    truth = json.loads(docs.pop("truth.json"))

    def pack():
        f = BytesIO()
        with x215.zipfile.ZipFile(f, "w") as z:
            z.writestr("truth.json", json.dumps(truth))
            for n, b in docs.items():
                z.writestr(n, b)
        return f.getvalue()

    truth["cases"][0]["minutes"] = 4.5
    truth["cases"][1]["truth"] = deepcopy(truth["cases"][0]["truth"])
    truth["cases"][0]["truth"]["header"]["thickness"] = 19
    m = flow(x215, archive=pack())["metrics"]
    assert (
        m["missed"] == m["false_accepts"] == 1
        and m["minutes_sum"] == 4.5
        and m["miss_rate"] == 0.5
    )
    truth["cases"][0]["sha256"] = "0" * 64
    with pytest.raises(ValueError):
        flow(x215, archive=pack())
