"""Acceptance examples for the independent mesh mode in X204."""

import copy
import hashlib
import json

import pytest

from frametrace.advisor.plant import plant_winding
from frametrace.geometry_next import winding
from frametrace.studio_ops import x204, x205
from frametrace.workbench import checked, execute


def tetra():
    return {
        "points_mm": [[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]],
        "triangles": [[0, 1, 2], [0, 1, 3], [0, 3, 2], [1, 2, 3]],
    }


def broken(kind):
    d = tetra()
    pts, faces = d["points_mm"], d["triangles"]
    if kind == "boundary_edges":
        faces.pop()
    elif kind == "duplicate_faces":
        faces.append([2, 1, 0])
    elif kind == "isolated_vertices":
        pts.append([1, 1, 1])
    elif kind == "nonmanifold_edges":
        pts.append([7, -1, 10])
        faces.append([0, 1, 4])
    elif kind == "degenerate_faces":
        pts[2] = [5, 0, 0]
    elif kind == "split_vertices":
        pts.extend([[-10, 0, 0], [0, -10, 0], [0, 0, -10]])
        faces.extend([[0, 4, 5], [0, 4, 6], [0, 6, 5], [4, 5, 6]])
    elif kind in ("shells", "nested"):
        pts.extend(
            [[x / 10 + (20 if kind == "shells" else 1) for x in p] for p in pts[:4]]
        )
        faces.extend([[v + 4 for v in t] for t in faces[:4]])
    elif kind == "flat":
        pts[3] = [2, 2, 0]
    return d


def run(ctx, mesh):
    raw = json.dumps(mesh, indent=2).encode() + b"\n"
    result = execute(
        ctx.store,
        ctx.pid,
        1,
        "x204",
        {"source": x204.WINDING},
        {"indexed": ("mesh.json", raw)},
        {"x204": x204},
    )
    assert checked(ctx.store, result, "original.json").read_bytes() == raw
    audit = json.loads(checked(ctx.store, result, "winding-audit.json").read_bytes())
    assert audit["source_sha256"] == hashlib.sha256(raw).hexdigest()
    assert not audit["manufacturing_approved"]
    return result, audit


@pytest.mark.parametrize(
    "defect",
    [
        "boundary_edges",
        "duplicate_faces",
        "isolated_vertices",
        "nonmanifold_edges",
        "degenerate_faces",
        "split_vertices",
        "shells",
        "nested",
        "flat",
    ],
)
def test_unsafe_indices_produce_only_diagnostics(dbctx, defect):
    d = broken(defect)
    original = copy.deepcopy(d)
    with pytest.raises(ValueError):
        plant_winding(d)
    result, report = run(dbctx, d)
    assert d == original and report["state"] == "blocked" and report["issues"]
    assert "triangles" not in report and "reversed" not in report
    assert {f["name"] for f in result["files"]} == {
        "original.json",
        "winding-audit.json",
    }
    top = report["topology"]
    if defect in ("shells", "nested"):
        assert top["shells"] == 2 and top["faces_per_shell"] == [4, 4]
    elif defect != "flat":
        assert top[defect] > 0 and top["examples"][defect]
    if defect != "flat":
        assert top["through_holes"] is None


def test_thin_part_and_reversible_index_patch(dbctx):
    d = tetra()
    d["points_mm"][3][2] = 0.05
    result, report = run(dbctx, d)
    repaired = checked(dbctx.store, result, "oriented.json")
    assert (
        report["oriented_sha256"] == hashlib.sha256(repaired.read_bytes()).hexdigest()
    )
    assert report["reversed"] == [0] and report["state"] == "review"
    assert report["invariant_sha256"] == report["repaired_invariant_sha256"]
    assert report["wall"]["shortest"]["distance_mm"] < 0.05
    assert report["wall"]["below_limit"] > 0 and not report["wall"]["minimum_certified"]
    assert (
        report["consistent_volume_mm3"]
        == report["algebraic_mm3"]
        == pytest.approx(5 / 6)
    )
    fixed = json.loads(repaired.read_bytes())
    assert not plant_winding(fixed)["reversed"]
    for i in report["reversed"]:
        face = fixed["triangles"][i]
        face[1], face[2] = face[2], face[1]
    assert fixed == d


def test_thickness_sampling_takes_first_exit():
    # An independent pair of parallel, outward-facing triangles at two offsets.
    points = [[0, 0, 0], [0, 3, 0], [3, 0, 0]]
    for z in (10, 0.25):
        points.extend([[0, 0, z], [3, 0, z], [0, 3, z]])
    sample = winding.sample_walls(points, [[0, 1, 2], [3, 4, 5], [6, 7, 8]], 0.4)
    assert sample["readings"][0] == {"source": 0, "exit": 2, "distance_mm": 0.25}
    assert sample["hits"] == 2 and sample["samples"] == 3


@pytest.mark.parametrize(
    "raw",
    [b"", b"{", b'{"points_mm":[],"points_mm":[],"triangles":[]}', b"[]", b"\xff"],
)
def test_unparseable_input_produces_no_files(fake_ctx, raw):
    with pytest.raises(ValueError):
        x204.run(fake_ctx, {"source": x204.WINDING, "indexed": raw})
    assert not list(fake_ctx.out.iterdir())


@pytest.mark.parametrize("value", [-1, True, 1.5, 4])
def test_never_wrap_or_coerce_bad_indices(value):
    mesh = tetra()
    mesh["triangles"][0][0] = value
    with pytest.raises(ValueError, match="索引"):
        winding.review(mesh)


def test_x205_cannot_promote_a_repaired_index_list(fake_ctx, monkeypatch):
    monkeypatch.setattr(x205, "subject", lambda *_: (None, [], "step", "mesh", None))
    fake_ctx.latest = lambda _: {"data": winding.review(tetra())}
    with pytest.raises(ValueError, match="X204"):
        x205.run(fake_ctx, {"source": "参数树零件"})


def test_reject_nonfinite_dimensions():
    mesh = tetra()
    mesh["points_mm"][1][0] = float("nan")
    with pytest.raises(ValueError, match="坐标"):
        winding.review(mesh)
