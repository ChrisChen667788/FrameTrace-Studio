"""Independent checks for workshop receipts and meshopt support."""

import json
import shutil
import struct

import pytest
from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.studio_ops import v208
from tools.workshop_audit import audit, check_outputs, domain, select_entries
from tools.workshop_cases import pack
from tools.workshop_probe import MARKER, checked_file, digest, save


def mesh(compressed=True, **overrides):
    # Meshoptimizer 0.22 encodeVertexBuffer: (0,0,1), (1,0,0), (2,3,5).
    raw = (
        bytes.fromhex(
            "a00000013c000000ffff01380000007e0000010c00000080010c000000800000013c000000ffbf013c0000007d80000000000000000000000000000000000000000000000000000000000000803f"
        )
        if compressed
        else struct.pack("<9f", 0, 0, 1, 1, 0, 0, 2, 3, 5)
    )
    view = {"buffer": int(compressed), "byteLength": 36, "byteStride": 12}
    if compressed:
        ext = {
            "buffer": 0,
            "byteLength": len(raw),
            "byteStride": 12,
            "count": 3,
            "mode": "ATTRIBUTES",
        }
        view["extensions"] = {"EXT_meshopt_compression": ext | overrides}
    obj = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(raw)}, {"byteLength": 36}],
        "bufferViews": [view],
        "accessors": [
            {"type": "VEC3", "componentType": 5126, "count": 3, "bufferView": 0}
        ],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
    }
    src = json.dumps(obj).encode()
    src += b" " * (-len(src) % 4)
    raw += b"\0" * (-len(raw) % 4)
    return (
        struct.pack("<4s4I", b"glTF", 2, 28 + len(src) + len(raw), len(src), 0x4E4F534A)
        + src
        + struct.pack("<I4s", len(raw), b"BIN\0")
        + raw
    )


@pytest.mark.skipif(
    not shutil.which("node") or not v208._DECODER.is_file(), reason="前端依赖未安装"
)
def test_compressed_vertices_equal_source():
    raw = v208.inventory(mesh(False), 10)
    compressed = v208.inventory(mesh(), 10)
    assert raw["rows"] == compressed["rows"]
    assert compressed["meshopt_views"] == 1 and compressed["vertex_count"] == 3
    assert compressed["rows"][0]["局部包围尺寸 mm"] == "20.0 × 30.0 × 50.0"


def test_no_node_keeps_uncompressed_local(monkeypatch, fake_ctx):
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    assert v208.inventory(mesh(False), None)["meshopt_views"] == 0
    with pytest.raises(v208.DecoderUnavailable, match="未压缩 GLB"):
        v208.run(fake_ctx, {"model": mesh(), "source": "待确认"})


@pytest.mark.parametrize(
    "bad",
    [
        {"byteOffset": -1},
        {"count": 99999999},
        {"filter": "invalid"},
        {"byteLength": 40000000},
        {"mode": "INDICES"},
        {"buffer": 1},
    ],
)
def test_invalid_compressed_view_never_invokes_node(monkeypatch, bad):
    def reject(*args, **kw):
        pytest.fail("invalid data reached decoder")

    monkeypatch.setattr(v208.subprocess, "run", reject)
    with pytest.raises(ValueError):
        v208.inventory(mesh(**bad), None)


def test_corrupt_archive_and_domain():
    b = pack({"sample.txt": b"known-value"}).replace(b"known-value", b"wrong-value")
    with pytest.raises(ValueError):
        checked_file({"name": "z.zip", "size": len(b), "sha256": digest(b)}, b)
    assert domain("n100", {"gate": "延后", "passed": False, "public": False})
    assert not domain("n100", {"gate": "延后", "passed": False, "public": True})
    assert not domain("x511", {"physical_machines_verified": True})


@pytest.mark.parametrize("only", [[], ["v200", "v200"], ["v20"], ["n055"]])
def test_audit_requires_distinct_exact_ids(only):
    entry = {"id": "v200"}
    with pytest.raises(ValueError):
        select_entries({"tools": [entry], "total": 1}, only)
    with pytest.raises(ValueError):
        select_entries({"tools": [entry, entry], "total": 2}, ["v200"])


def test_audit_checks_delegated_and_fileless_contracts():
    entry = {"files": [{"name": "timeline.json"}]}
    current = {
        "output_writer": "n045.output",
        "output_hints": ["timeline.json"],
        "result_hint": "",
    }
    assert check_outputs(entry, current)["observed"] == ["timeline.json"]
    with pytest.raises(ValueError, match="委托"):
        check_outputs({"files": []}, current)
    with pytest.raises(ValueError, match="无文件"):
        check_outputs(
            entry, {"output_writer": "", "output_hints": [], "result_hint": "返回草稿"}
        )
    with pytest.raises(ValueError, match="重复"):
        check_outputs({"files": entry["files"] * 2}, current)


def test_real_response_readback_and_corruption(dbctx):
    root = dbctx.store.root
    out = root.parent / "scratch"
    out.mkdir()
    (out / ".workshop").write_text(MARKER)
    dbctx.store.close()
    root.rename(out / "local")
    with TestClient(
        create_app(out / "local"), headers={"x-frametrace": "local"}
    ) as api:
        reply = api.post(
            f"/api/studio/{dbctx.pid}/1/run/v200", json={"checker": "DEMO"}
        ).raise_for_status()
        row = reply.json()
        path = (
            out / "local" / dbctx.pid / "studio" / row["rid"] / row["files"][0]["name"]
        )
        artifact = row["files"][0]
        f = artifact | {"check": checked_file(artifact, path.read_bytes())}
    record = {
        "id": "v200",
        "title": "测试",
        "state": "verified",
        "http": 200,
        "material": "synthetic",
        "files": [f],
        "result_sha256": digest(reply.content),
        "summary": row["result"]["summary"],
    }
    save(
        out / "workshop.json",
        {"version": row["version"], "total": 1, "tools": [record]},
    )
    assert audit(out)["passed"]
    full = (out / "audit.json").read_bytes()
    pending = {"id": "v112", "state": "pending"}
    save(
        out / "workshop.json",
        {"version": row["version"], "total": 2, "tools": [record, pending]},
    )
    sample = audit(out, only=["v200"])
    assert sample["selection_consistent"] and not sample["passed"]
    assert not sample["independent_acceptance"]
    assert sample["records"][0]["outputs"]["observed"] == [artifact["name"]]
    assert sample["selected"] == 1 and sample["catalog_total"] == 2
    assert not audit(out, only=["v200", "v112"])["selection_consistent"]
    assert (out / "audit.json").read_bytes() == full
    path.write_bytes(b"bad")
    assert not audit(out, only=["v200"])["selection_consistent"]
    save(
        out / "workshop.json",
        {"version": row["version"], "total": 1, "tools": [record]},
    )
    assert not audit(out)["passed"]


@pytest.mark.parametrize(
    ("op", "correct", "wrong"),
    [
        (
            "v502",
            {"held": 800, "available": 9200, "cap": 10000, "paid": 0},
            {"available": 9201},
        ),
        ("v211", {}, {}),
        ("v401", {"frames": 624, "samples": 1248000}, {"samples": 1247999}),
        (
            "n069",
            {
                "length": 135,
                "at": 135,
                "frames": 572,
                "combined": 707,
                "segments": [1, 2, 3],
            },
            {"combined": 708},
        ),
        (
            "x501",
            {
                "summary_data": {
                    "paid": 250,
                    "seconds": 30,
                    "per_minute": 500,
                    "pending": 0,
                    "failure_cost": 0,
                }
            },
            {
                "summary_data": {
                    "paid": 250,
                    "seconds": 30,
                    "per_minute": 501,
                    "pending": 0,
                    "failure_cost": 0,
                }
            },
        ),
    ],
)
def test_rules_reject_altered_outcomes(op, correct, wrong, tmp_path):
    from tools.workshop_rules import engineering

    def prior(_key):
        return {"per_minute": 500}

    rows = (
        [{"新时长帧": 624, "原时长帧": 572, "新增停留帧": 52}] if op == "v401" else []
    )
    if op == "v211":
        rows = [{"相交对象": "RIGHT", "开始 t": 68 / 145, "结束 t": 120 / 145}]
    assert engineering(op, correct, rows, {}, tmp_path, prior)
    if op == "v211":
        rows[0]["结束 t"] = 121 / 145
    assert not engineering(op, correct | wrong, rows, {}, tmp_path, prior)
