"""14. A bored plate with a known analytic volume and independent recovery path."""

import hashlib
import json

import pytest

from frametrace.geometry_next.winding import review
from frametrace.studio_ops import x204
from frametrace.workbench import checked, execute


def plate(half_bore, height):
    # Each ring is CCW. Index offsets 0/4 are exterior, 8/12 interior.
    pts = [
        [100000 + x, 200000 + y, z]
        for r in (20, half_bore)
        for z in (0, height)
        for x, y in ((-r, -r), (r, -r), (r, r), (-r, r))
    ]
    faces = []
    for i in range(4):
        j = (i + 1) % 4
        for a, b, c, d in (
            (i, j, j + 4, i + 4),
            (i + 8, i + 12, j + 12, j + 8),
            (i + 4, j + 4, j + 12, i + 12),
            (i, i + 8, j + 8, j),
        ):
            faces.extend([[a, b, c], [a, c, d]])
    for idx in (0, 10, 21, 30):
        faces[idx].reverse()
    return {"points_mm": pts, "triangles": faces}


@pytest.mark.parametrize("half_bore", [2, 5, 9, 15, 19])
@pytest.mark.parametrize("height", [0.125, 1, 7, 15])
def test_square_bore_keeps_genus_and_analytic_volume(half_bore, height):
    mesh = plate(half_bore, height)
    original = hashlib.sha256(json.dumps(mesh).encode()).digest()
    result = review(mesh)
    assert result["state"] == "review" and not result["manufacturing_approved"]
    assert result["reversed"] == [0, 10, 21, 30]
    assert result["topology"]["through_holes"] == result["after"]["through_holes"] == 1
    assert result["algebraic_mm3"] == pytest.approx(
        (40**2 - (2 * half_bore) ** 2) * height
    )
    assert hashlib.sha256(json.dumps(mesh).encode()).digest() == original


def test_missing_inner_face_cannot_be_silently_capped():
    mesh = plate(9, 3)
    mesh["triangles"].pop(2)
    result = review(mesh)
    assert result["state"] == "blocked" and "triangles" not in result
    assert result["topology"]["boundary_edges"] == 3
    assert result["topology"]["through_holes"] is None


def test_discard_repair_and_reopen_original_with_bore(dbctx):
    raw = json.dumps(plate(17, 2), indent=1).encode() + b"\r\n"

    def run(source):
        return execute(
            dbctx.store,
            dbctx.pid,
            1,
            "x204",
            {"source": x204.WINDING},
            {"indexed": ("plate.json", source)},
            {"x204": x204},
        )

    first = run(raw)
    fixed = json.loads(checked(dbctx.store, first, "oriented.json").read_bytes())
    assert not review(fixed)["reversed"]
    original = checked(dbctx.store, first, "original.json").read_bytes()
    assert original == raw
    second = run(original)
    replay = json.loads(checked(dbctx.store, second, "winding-audit.json").read_bytes())
    assert replay["source_sha256"] == hashlib.sha256(raw).hexdigest()
    assert replay["reversed"] == [0, 10, 21, 30]
    assert replay["topology"]["through_holes"] == 1
