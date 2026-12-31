"""Native STEP/GLB pairs and negative controls for the datum trace."""

import hashlib
import json
import struct
from copy import deepcopy

import pytest

from frametrace.geometry_next.datum_geometry import DXF, TREE, inspect_pair
from frametrace.production import defaults
from frametrace.studio_ops import n033, n034, n035, x201, x202, x203
from frametrace.workbench import Context, execute


@pytest.fixture
def pair(fake_ctx):
    records = {}
    fake_ctx.latest = records.get
    fake_ctx.file = lambda _op, name: fake_ctx.out / name

    def run(module, **options):
        op = module.__name__.split(".")[-1]
        records[op] = r = module.run(
            fake_ctx, deepcopy(defaults(module.SPEC)) | options
        )
        return r["data"]

    return run, records


def build(pair, family="panel"):
    run, _ = pair
    design = run(n033, family=family)
    run(n034)
    run(n035)
    return design


@pytest.mark.parametrize(
    "family", ["panel", "flange", "mount", "sleeve", "shaft", "gasket", "rail"]
)
def test_step_and_indexed_geometry(fake_ctx, pair, family):
    design = build(pair, family)
    before = {p.name: p.read_bytes() for p in fake_ctx.out.iterdir()}
    r = inspect_pair(fake_ctx, TREE)
    assert not r["manufacturing_approved"]
    assert len(r["checks"]) == 9 + 6 * len(design["features"])
    assert len({c["name"] for c in r["checks"]}) == len(r["checks"])
    assert all(
        abs(c["step_mm"] - c["nominal_mm"]) < 1e-4
        and abs(c["mesh_mm"] - c["step_mm"]) < 0.05
        for c in r["checks"]
    )
    assert r["mesh_sha256"] == hashlib.sha256(before["part.glb"]).hexdigest()
    assert r["step_sha256"] == hashlib.sha256(before["part.step"]).hexdigest()
    assert before == {p.name: p.read_bytes() for p in fake_ctx.out.iterdir()}
    json.dumps(r, allow_nan=False)


def test_dxf_real_store(dbctx):
    ops = {m.__name__.split(".")[-1]: m for m in (x201, x202, x203)}
    candidate = None
    for op in ops:
        opts = (
            {"reason": "local-only", "candidate": candidate, "release": True}
            if op == "x202"
            else {}
        )
        receipt = execute(dbctx.store, dbctx.pid, 1, op, opts, {}, ops)
        candidate = receipt["result"]["data"]["id"]
    ctx = Context(dbctx.store, dbctx.pid, 1, dbctx.out)
    r = inspect_pair(ctx, DXF)
    values = {x["name"]: x for x in r["checks"]}
    assert r["outline_edges_checked"] == 7
    assert values["H02.depth"]["step_mm"] == pytest.approx(4, abs=1e-6)
    assert values["H02.z"]["mesh_mm"] == pytest.approx(8)
    assert values["H01.x"]["mesh_mm"] == pytest.approx(14)
    assert values["span.x"]["mesh_mm"] == pytest.approx(105)
    assert values["H03.d"]["mesh_mm"] == pytest.approx(14)


@pytest.mark.parametrize("filename", ["part.step", "part.glb"])
def test_reject_stale_or_altered_files(fake_ctx, pair, filename):
    build(pair)
    p = fake_ctx.out / filename
    p.write_bytes(p.read_bytes() + b" ")
    with pytest.raises(ValueError, match="工程件内容变化"):
        inspect_pair(fake_ctx, TREE)


def test_reject_changed_tree_or_unknown_source(fake_ctx, pair):
    build(pair)
    pair[0](n033, family="shaft")
    with pytest.raises(ValueError):
        inspect_pair(fake_ctx, TREE)
    with pytest.raises(ValueError):
        inspect_pair(fake_ctx, "unknown")


@pytest.mark.parametrize(
    "defect",
    [
        "node",
        "animation",
        "indices",
        "nonfinite",
        "lying-box",
        "mirror",
        "rewound-mirror",
        "outline-drift",
        "offset",
        "sparse",
    ],
)
def test_refuse_even_with_an_updated_receipt(fake_ctx, pair, defect):
    run, records = pair
    c = run(x201)
    run(x202, candidate=c["id"], reason="demo", release=True)
    run(x203)
    path = fake_ctx.out / "profile.glb"
    doc, raw = n034.read_glb(path.read_bytes())
    data = bytearray(raw)
    if defect == "node":
        doc["nodes"][0]["scale"] = [-1, 1, 1]
    elif defect == "animation":
        doc["animations"] = [{}]
    elif defect == "indices":
        struct.pack_into("<I", data, doc["bufferViews"][2]["byteOffset"], 2**32 - 1)
    elif defect == "nonfinite":
        struct.pack_into("<f", data, 0, float("nan"))
    elif defect == "lying-box":
        doc["accessors"][0]["min"][0] -= 0.01
    elif defect == "offset":
        doc["accessors"][0]["byteOffset"] = 12
    elif defect == "sparse":
        doc["accessors"][0]["sparse"] = {"count": 1}
    elif defect == "outline-drift":
        # Shift only a non-extreme corner while preserving all holes and the bounding box.
        for i in range(doc["accessors"][0]["count"]):
            x, y = struct.unpack_from("<2f", data, 12 * i)
            if abs(x - 0.083) < 1e-7 and abs(y - 0.036) < 1e-7:
                struct.pack_into("<f", data, 12 * i, 0.082)
    elif defect in {"mirror", "rewound-mirror"}:
        # Reflect all positions through the x midpoint, preserving the declared box.
        vertices = doc["accessors"][0]
        for i in range(vertices["count"]):
            x = struct.unpack_from("<f", data, 12 * i)[0]
            xmax = struct.unpack_from("<f", struct.pack("<f", 0.105))[0]
            struct.pack_into("<f", data, 12 * i, xmax - x)
            if defect == "rewound-mirror":
                n = doc["bufferViews"][1]["byteOffset"] + 12 * i
                struct.pack_into("<f", data, n, -struct.unpack_from("<f", data, n)[0])
        if defect == "rewound-mirror":
            for view in doc["bufferViews"][2:]:
                start = view["byteOffset"]
                for i in range(start, start + view["byteLength"], 12):
                    a, b, c = struct.unpack_from("<3I", data, i)
                    struct.pack_into("<3I", data, i, a, c, b)
    n034.write_glb(path, doc, data)
    records["x203"]["data"]["mesh_sha256"] = hashlib.sha256(
        path.read_bytes()
    ).hexdigest()
    message = {
        "mirror": "镜像",
        "rewound-mirror": "侧壁|双环",
        "outline-drift": "轮廓基准点",
    }.get(defect)
    with pytest.raises(ValueError, match=message):
        inspect_pair(fake_ctx, DXF)
