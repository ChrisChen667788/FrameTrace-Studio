"""Closed-shell controls from occupied grid cells, independent of the repair code.

Hole counts follow the channels cut into each solid. Volumes are sums of cell
volumes in mm³. All scales and shears are dyadic to keep exact coordinates even
for the specimens translated hundreds of kilometres from the local origin.
"""

import hashlib
import json
from collections import Counter
from itertools import product
from math import fsum, prod

import pytest

from frametrace.advisor.plant import plant_winding


def _surface(cells, pitch, origin, shear):
    """Triangulate only exposed cell sides. Adjacent sides share corner IDs."""
    points = {}
    faces = []

    def index(p):
        x, y, z = (a * b for a, b in zip(p, pitch))
        # Triangular transform with unit determinant, followed by translation.
        q = (x + shear * y, y + shear * z, z)
        vertex = tuple(a + b for a, b in zip(origin, q))
        return points.setdefault(vertex, len(points))

    for cell in sorted(cells):
        for axis, sign in product(range(3), (-1, 1)):
            neighbor = list(cell)
            neighbor[axis] += sign
            if tuple(neighbor) in cells:
                continue
            corners = []
            for u, v in ((0, 0), (1, 0), (1, 1), (0, 1)):
                p = list(cell)
                p[axis] += int(sign > 0)
                p[(axis + 1) % 3] += u
                p[(axis + 2) % 3] += v
                corners.append(index(p))
            a, b, c, d = corners if sign > 0 else reversed(corners)
            faces.extend([[a, b, c], [a, c, d]])
    return {"points_mm": [list(point) for point in points], "triangles": faces}


def fixtures():
    """Yield name, uncorrected input, analytic volume and known handle count."""
    unit = (1, 1, 1)
    far = (800_000_000, -750_000_000, 600_000_000)
    slots = {(1, 1), (1, 2), (3, 2), (3, 3)}
    # The two intersecting channels form a tree with four exits, hence three
    # handles. The cube frame has 12 edges and 8 corners, hence five handles.
    cases = [
        ("cube", unit, unit, lambda x, y, z: False, 0),
        ("thin-foil", (4, 2, 1), (12, 7, 1 / 1024), lambda x, y, z: False, 0),
        ("notch", (4, 3, 1), (1, 2, 3), lambda x, y, z: x == 1 and y < 2, 0),
        ("blind", (3, 3, 3), unit, lambda x, y, z: x == y == 1 and z > 0, 0),
        ("square", (3, 3, 1), unit, lambda x, y, z: x == y == 1, 1),
        ("oblong", (5, 3, 1), (4, 3, 2), lambda x, y, z: y == 1 and 0 < x < 4, 1),
        (
            "elbow",
            (4, 4, 1),
            unit,
            lambda x, y, z: (x, y) in {(1, 1), (1, 2), (2, 2)},
            1,
        ),
        ("thin-wall", (3, 3, 2), (1 / 512, 4, 8), lambda x, y, z: x == y == 1, 1),
        ("x-channel", (2, 3, 3), (2, 3, 4), lambda x, y, z: y == z == 1, 1),
        ("y-channel", (3, 2, 3), (5, 1, 2), lambda x, y, z: x == z == 1, 1),
        ("parallel", (5, 3, 1), unit, lambda x, y, z: y == 1 and x % 2, 2),
        ("offset", (5, 5, 1), (2, 1, 1), lambda x, y, z: (x, y) in slots, 2),
        ("parallel-x", (1, 5, 3), (7, 2, 3), lambda x, y, z: z == 1 and y % 2, 2),
        ("parallel-y", (3, 2, 5), (3, 2, 1), lambda x, y, z: x == 1 and z % 2, 2),
        ("cross", (3, 3, 3), unit, lambda x, y, z: z == 1 and (x == 1 or y == 1), 3),
        (
            "three-slits",
            (7, 4, 1),
            (3, 5, 1 / 128),
            lambda x, y, z: x % 2 and 0 < y < 3,
            3,
        ),
        ("four-bore", (5, 5, 1), unit, lambda x, y, z: x % 2 and y % 2, 4),
        ("frame", (3, 3, 3), unit, lambda x, y, z: (x, y, z).count(1) >= 2, 5),
        ("six-bore", (7, 5, 1), (2, 3, 4), lambda x, y, z: x % 2 and y % 2, 6),
        ("grille", (7, 7, 1), (3, 1, 1 / 256), lambda x, y, z: x % 2 and y % 2, 9),
    ]
    for i, (name, shape, pitch, cut, holes) in enumerate(cases):
        cells = {p for p in product(*map(range, shape)) if not cut(*p)}
        origin = far if i % 2 else (0, 0, 0)
        mesh = _surface(cells, pitch, origin, 0.5 if i % 3 else 0)
        # Include a fully inverted shell and local damage on both starting
        # parities. Cyclic shifts change triangle anchors without flipping normals.
        for k, face in enumerate(mesh["triangles"]):
            shift = (i + k) % 3
            face[:] = face[shift:] + face[:shift]
            if not i or (k * 7 + i) % 11 < 5:
                face.reverse()
        yield name, mesh, len(cells) * prod(pitch), holes


def _x_flux(points, faces):
    """Divergence theorem with vector field (x-x0, 0, 0), not tetrahedra."""
    x0 = points[0][0]

    def flux(a, b, c):
        twice_area = (b[1] - a[1]) * (c[2] - a[2]) - (c[1] - a[1]) * (b[2] - a[2])
        return twice_area * ((a[0] - x0) + (b[0] - x0) + (c[0] - x0))

    return fsum(flux(points[i], points[j], points[k]) for i, j, k in faces) / 6


def _hash(value):
    return hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


@pytest.mark.parametrize(
    "name,mesh,volume,holes",
    [pytest.param(*case, id=case[0]) for case in fixtures()],
)
def test_reorient_grid_shell(name, mesh, volume, holes):
    before = _hash(mesh)
    result = plant_winding(mesh)
    assert _hash(mesh) == before
    assert result["ok"] and result["manufacturing_approved"] is False
    points, source = mesh["points_mm"], mesh["triangles"]
    faces = result["triangles"]
    assert result["invariant_sha256"] == _hash([points, [sorted(f) for f in source]])
    assert [sorted(f) for f in faces] == [sorted(f) for f in source]
    assert result["reversed"] == [i for i, f in enumerate(source) if f != faces[i]]
    assert result["reversed"]
    directed = Counter((u, v) for f in faces for u, v in zip(f, f[1:] + f[:1]))
    assert all(n == directed[v, u] == 1 for (u, v), n in directed.items())
    assert result["algebraic_mm3"] == _x_flux(points, faces) == volume
    repaired = dict(mesh, triangles=faces)
    digest = _hash(repaired)
    again = plant_winding(repaired)
    assert _hash(repaired) == digest and _hash(mesh) == before
    assert again["invariant_sha256"] == result["invariant_sha256"]
    assert again["triangles"] == faces and not again["reversed"]
    assert again["conflicting_edges_before"] == 0
    assert (
        result["topology"]["through_holes"]
        == again["topology"]["through_holes"]
        == holes
    )
