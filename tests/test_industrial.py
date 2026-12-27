"""Revision-bound engineering reports and actual Open CASCADE derivatives."""

import csv
import math
import json
from hashlib import sha256
from io import BytesIO, StringIO
from zipfile import ZipFile
import struct

from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.responses import JSONResponse
import pytest
from pydantic import ValidationError

from frametrace import cad
from frametrace.industrial import (
    mount,
    analyze,
    Analyze,
    parse,
    Parse,
    Fit,
    fit,
    profile,
    measure,
    Measure,
    hole_csv,
    mate,
    Mate,
)
from frametrace.projects import sample
from frametrace.store import Store, Stale


@pytest.fixture(scope="module")
def engineering(tmp_path_factory):
    """Use real workspace revisions in a fresh database, without a port."""
    store = Store(tmp_path_factory.mktemp("test-industrial"))
    app = FastAPI()
    mount(app, lambda: store)

    @app.exception_handler(ValueError)
    async def fail(req, e):
        return JSONResponse({"detail": str(e)}, 409 if isinstance(e, Stale) else 422)

    try:
        with TestClient(app) as client:
            ids = {}
            for k in ("flange", "panel", "sleeve", "rail"):
                pid = store.create(sample(k))
                store.submit(pid, 1).result(timeout=180)
                state = store.view(pid)
                assert state["status"] == "ready", state["error"]
                ids[k] = pid
            yield store, client, ids
    finally:
        store.close()


def test_dimension_csv():
    p = cad.defaults()
    text = "field,value,unit\n" + "\n".join(
        f"{k},{v},{'个' if k == 'hole_count' else 'mm'}"
        for k, v in p.items()
        if k not in ["unit", "kind"]
    )

    def convert(x):
        return parse(Parse(kind="flange", text=x))

    assert convert(text) == p
    assert convert(text.replace("thickness,16,mm", "厚度,0.5,in"))["thickness"] == 12.7
    assert convert(text.replace("thickness,16,mm", "厚度,1.6,cm"))["thickness"] == 16
    for err in [
        text + "\n厚度,16,mm",
        text.replace("16,mm", "16,um"),
        text.replace("16,mm", "0.3333,in"),
        text.split("hole_count")[0],
        text.replace("8,个", "8,mm"),
    ]:
        with pytest.raises(ValueError):
            convert(err)


def test_sleeve_solid(engineering):
    store, _, ids = engineering
    r = store.view(ids["sleeve"])["report"]
    assert r["hole_count"] == 0 and r["solid_count"] == 1
    assert {c["feature"] for c in r["cylinders"]} == {"centre", "shell"}
    assert math.isclose(r["volume_mm3"], 15000 * math.pi, rel_tol=1e-8)
    p = cad.defaults("sleeve")
    assert cad.read_drawing(cad.drawing(p)) == p
    for d in (40, 40.5, 39.99):
        with pytest.raises(ValueError):
            cad.validate(dict(p, bore_diameter=d))


def test_rail_array(engineering):
    store, _, ids = engineering
    r = store.view(ids["rail"])["report"]
    assert r["hole_count"] == 10 and r["passed"] and not r["manufacturing_approved"]
    assert [
        round(c["centre_mm"][1], 8)
        for c in r["cylinders"]
        if c["feature"].startswith("mount-")
    ] == [32, 16, 0, -16, -32] * 2
    p = cad.defaults("rail")
    assert cad.read_drawing(cad.drawing(p)) == p
    for item in [
        dict(rows=25),
        dict(rows=3.3),
        dict(row_pitch=24),
        dict(row_pitch=6),
        dict(edge_x=75),
    ]:
        with pytest.raises(ValueError):
            cad.validate(dict(p, **item))


def test_holes_table(engineering):
    store, client, ids = engineering
    pid = ids["flange"]
    path = f"/api/industrial/{pid}/1/holes.csv"
    req = client.get(path)
    assert req.status_code == 200 and "attachment" in req.headers["content-disposition"]
    rows = list(csv.DictReader(StringIO(req.content.decode("utf-8-sig"))))
    assert len(rows) == 9 and not any(x["feature"] == "shell" for x in rows)
    assert float(rows[0]["diameter_mm"]) == 64
    assert float(rows[1]["x_mm"]) == 54 and float(rows[1]["y_mm"]) == 0
    assert client.get(path.replace("/1/", "/2/")).status_code == 409
    file = store.root / pid / "1/model.step"
    original = file.read_bytes()
    try:
        file.write_bytes(original + b" changed")
        assert client.get(path).status_code == 422
    finally:
        file.write_bytes(original)


def test_ligament():
    p = cad.defaults()
    r = analyze(Analyze(params=p, margin=11))
    assert r["margin"] == 11
    assert r["minimum"] == 140 / 2 - 108 / 2 - 11 / 2 == 10.5
    assert len(r["violations"]) == 8 and all(
        item[2] == "edge" for item in r["violations"]
    )
    assert not analyze(Analyze(params=p, margin=10))["violations"]
    assert analyze(Analyze(params=cad.defaults("sleeve")))["minimum"] == 10
    with pytest.raises(ValidationError):
        Analyze(params=p, margin=-1)


def test_fit_limits():
    case = dict(
        params=cad.defaults(),
        shaft=63.98,
        bore_lo=0,
        bore_hi=0.02,
        shaft_lo=-0.01,
        shaft_hi=0.01,
    )
    r = fit(Fit(**case))
    assert (r["minimum"], r["maximum"], r["label"]) == (0.01, 0.05, "间隙")
    for d, label in [(64, "过渡"), (64.5, "过盈"), (63.99, "接触边界")]:
        assert fit(Fit(**dict(case, shaft=d)))["label"] == label
    for x in (dict(bore_hi=-0.1), dict(shaft_lo=-65)):
        with pytest.raises(ValueError):
            fit(Fit(**dict(case, **x)))


def test_stock_estimate():
    case = dict(params=cad.defaults("sleeve"), price=125, density=7.85)
    a = analyze(Analyze(**case, quantity=1))
    b = analyze(Analyze(**case, quantity=2))
    assert a["utilization"] == pytest.approx(0.75)
    assert b["stock_kg"] == 2 * a["stock_kg"] and b["net_kg"] == 2 * a["net_kg"]
    assert b["cost"] == round(a["stock_kg"] * 2 * 125, 2)
    for x in (dict(price=-1), dict(quantity=0), dict(quantity=1.5), dict(density=0)):
        with pytest.raises(ValidationError):
            Analyze(**dict(case, **x))


def test_profile_dxf(engineering):
    store, client, ids = engineering
    for k, n in [("flange", 10), ("panel", 5), ("sleeve", 2), ("rail", 11)]:
        p = cad.defaults(k)
        r = client.get(f"/api/industrial/{ids[k]}/1/profile.dxf")
        assert r.status_code == 200 and r.content == profile(p)
        lines = r.content.decode("ascii").splitlines()
        assert lines[lines.index("$INSUNITS") + 2] == "4" and lines[-1] == "EOF"
        assert lines.count("CIRCLE") == n
        measured = store.view(ids[k])["report"]["cylinders"]
        expected = sorted(
            tuple(round(x, 6) for x in [*m["centre_mm"], m["diameter_mm"]])
            for m in measured
        )
        actual = []
        for i, t in enumerate(lines):
            if t == "CIRCLE":
                fields = dict(zip(lines[i + 1 : i + 15 : 2], lines[i + 2 : i + 15 : 2]))
                actual.append(
                    tuple(
                        round(x, 6)
                        for x in [
                            float(fields["10"]),
                            float(fields["20"]),
                            float(fields["40"]) * 2,
                        ]
                    )
                )
        assert sorted(actual) == expected
        segments = []
        for i, t in enumerate(lines):
            if t == "LINE":
                coords = dict(zip(lines[i + 1 : i + 19 : 2], lines[i + 2 : i + 20 : 2]))
                segments.append(
                    ((coords["10"], coords["20"]), (coords["11"], coords["21"]))
                )
        if k in ("rail", "panel"):
            assert len(segments) == 4 and all(
                a[1] == b[0] for a, b in zip(segments, segments[1:] + segments[:1])
            )
        else:
            assert not segments
        assert store.view(ids[k])["report"]["passed"]


def test_stl_scale(engineering):
    _, client, ids = engineering
    r = client.get(f"/api/industrial/{ids['flange']}/1/preview-mm.stl")
    assert r.status_code == 200 and r.headers["content-type"] == "model/stl"
    count = struct.unpack_from("<I", r.content, 80)[0]
    assert len(r.content) == 84 + 50 * count and count > 0
    z = [x[j] for x in struct.iter_unpack("<12fH", r.content[84:]) for j in (5, 8, 11)]
    assert max(z) - min(z) == pytest.approx(16)


def test_mating_pattern(engineering):
    store, client, ids = engineering
    ref = {"pid": ids["flange"], "v": 1}
    payload = dict(ref, other=ref, angle=45, threshold=0.01)
    r = client.post("/api/industrial/mate", json=payload).json()
    assert r["aligned"] and r["maximum"] < 1e-8
    assert [x["b"] for x in r["pairs"]] == [8, 1, 2, 3, 4, 5, 6, 7]
    r = client.post("/api/industrial/mate", json=dict(payload, angle=22.5)).json()
    assert not r["aligned"] and r["maximum"] > 1
    a = store.view(ids["flange"])["report"]
    b = store.view(ids["flange"])["report"]
    b["cylinders"][1]["diameter_mm"] += 1
    assert not mate(a, b, Mate(**payload))["aligned"]
    b["cylinders"].pop(2)
    with pytest.raises(ValueError):
        mate(a, b, Mate(**payload))
    assert (
        client.post(
            "/api/industrial/mate",
            json=dict(payload, other=dict(ref, pid=ids["panel"])),
        ).status_code
        == 422
    )


def test_measurements(engineering):
    store, client, ids = engineering
    ref = {"pid": ids["flange"], "v": 1}
    r = store.view(ref["pid"])["report"]
    text = hole_csv(r).decode("utf-8-sig")

    def check(t):
        return measure(Measure(**ref, text=t, centre=0.05, diameter=0.01), r)

    assert check(text)["within"]
    rows = text.splitlines()
    assert check("\n".join(rows[:-1]))["missing"] == ["mount-8"]
    for invalid in (
        text + rows[1],
        text.replace("mount-1", "part-channel"),
        text.replace("54.000000000000", "NaN"),
    ):
        with pytest.raises(ValueError):
            check(invalid)
    changed = text.replace("mount-1,54.000000000000", "mount-1,54.100000000000")
    result = client.post(
        "/api/industrial/measure",
        json=dict(ref, centre=0.05, diameter=0.01, text=changed),
    ).json()
    assert not result["within"]
    assert [x["feature"] for x in result["rows"] if not x["within"]] == ["mount-1"]


def test_variant_pack(engineering):
    store, client, ids = engineering
    payload = dict(pid=ids["flange"], v=1, thicknesses=[12, 18])
    resp = client.post("/api/industrial/batch", json=payload)
    assert resp.status_code == 200, resp.text[:300] if resp.status_code != 200 else ""
    with ZipFile(BytesIO(resp.content)) as z:
        index = json.loads(z.read("index.json"))
        assert index["count"] == 2 and not index["manufacturing_approved"]
        parts = index["items"]
        assert parts[0]["volume_mm3"] / parts[1]["volume_mm3"] == pytest.approx(2 / 3)
        for item in parts:
            assert set(item["files"]) == {
                "model.step",
                "model.glb",
                "parameters.json",
                "drawing.svg",
                "inspection.json",
            }
            for name, digest in item["files"].items():
                assert sha256(z.read(f"{item['folder']}/{name}")).hexdigest() == digest
    assert store.read(ids["flange"])[1].params["thickness"] == 16
    for issue in ([12, 12], [12, 18, 24, 30, 36, 42], [12, 0], [12, 15.1234]):
        assert (
            client.post(
                "/api/industrial/batch", json=dict(payload, thicknesses=issue)
            ).status_code
            == 422
        )
