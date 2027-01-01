"""Fluid support geometry in solver axes (metres), isolated from production caches."""

from itertools import permutations

import numpy as np

from .cg_field import require
from .cg_phase_surface import DEFAULT_RADIUS, layers


def field(points, h, n, radius):
    # Cell centres plus one guaranteed dry ghost layer. Keep every sample
    # within one diagonal of the zero isosurface at the true ball distance.
    require(n in (12, 24, 48, 64) and type(n) is int, "Unsupported spacing")
    require(0 < h <= 1 and 0.5 <= radius <= 1, "Bad support")
    x = (np.arange(-1, 2 * n + 1, dtype=float) + 0.5) / n - 1
    z = (np.arange(-1, n + 1, dtype=float) + 0.5) / n - 0.5
    outer = np.maximum(np.hypot(x[:, None], x[None, :])[:, :, None] - 1, abs(z) - 0.5)
    r = h * radius
    buf = np.full_like(outer, np.inf)
    reach = r + 2 / n
    for a, b, c in points:
        i, j, k = (
            slice(*q.searchsorted([p - reach, p + reach]))
            for q, p in ((x, a), (x, b), (z, c))
        )
        d = (
            (x[i, None, None] - a) ** 2
            + (x[None, j, None] - b) ** 2
            + (z[None, None, k] - c) ** 2
        )
        np.minimum(buf[i, j, k], d, out=buf[i, j, k])
    value = np.maximum(np.sqrt(buf) - r, outer)
    # Deterministic outside convention avoids duplicate vertices at grid nodes.
    value[np.abs(value) < 1e-11] = 1e-11
    return value, np.stack(np.meshgrid(x, x, z, indexing="ij"), axis=-1).reshape(-1, 3)


def iso(values, xyz):
    """Six tetrahedra around the same cube diagonal; share vertices by grid edge."""
    inside = values < 0
    has = inside[:-1, :-1, :-1].copy()
    full = has.copy()
    for idx in np.ndindex((2, 2, 2)):
        part = inside[
            tuple(slice(k, k + n - 1) for k, n in zip(idx, values.shape, strict=True))
        ]
        has |= part
        full &= part
    ids = np.ravel_multi_index(np.nonzero(has & ~full), values.shape)
    require(len(ids) > 0, "No resolved interface")
    v = values.ravel()
    total = len(v)
    step = [values.shape[1] * values.shape[2], values.shape[2], 1]
    diag = sum(step)
    offsets = np.array([[0, a, a + b, diag] for a, b, _ in permutations(step)])
    cells = (ids[:, None, None] + offsets).reshape(-1, 4)
    count = (v[cells] < 0).astype(np.int8) @ np.array([1, 2, 4, 8], dtype=np.int8)
    polys = []
    direction = []
    for mask in range(1, 15):
        subset = cells[count == mask]
        if not len(subset):
            continue
        a = [k for k in range(4) if mask & (1 << k)]
        b = [k for k in range(4) if k not in a]
        pairs = [(i, j) for i in a for j in b]
        if len(pairs) == 4:
            pairs = [pairs[k] for k in (0, 1, 3, 0, 3, 2)]
        edges = np.stack(
            [
                np.minimum(subset[:, i], subset[:, j]) * total
                + np.maximum(subset[:, i], subset[:, j])
                for i, j in pairs
            ],
            axis=1,
        )
        polygons = edges.reshape(-1, 3)
        polys.append(polygons)
        direction.append(
            np.repeat(
                xyz[subset[:, b[0]]] - xyz[subset[:, a[0]]], len(pairs) // 3, axis=0
            )
        )
    keys, inverse = np.unique(np.concatenate(polys).ravel(), return_inverse=True)
    lower, upper = np.divmod(keys, total)
    t = (v[lower] / (v[lower] - v[upper]))[:, None]
    require(np.isfinite(t).all() and ((t > 0) & (t < 1)).all(), "Invalid crossing")
    vertices = xyz[lower] + t * (xyz[upper] - xyz[lower])
    faces = inverse.reshape(-1, 3)
    p, q, r = vertices[faces].transpose(1, 0, 2)
    towards = np.einsum("ij,ij->i", np.cross(q - p, r - p), np.concatenate(direction))
    require(np.all(towards != 0), "Degenerate triangle")
    flip = towards < 0
    faces[flip] = faces[flip, ::-1]
    return vertices, faces


def measure(vertices, faces):
    require(
        vertices.ndim == 2
        and faces.ndim == 2
        and vertices.shape[1] == faces.shape[1] == 3
        and len(faces) > 0
        and np.isfinite(vertices).all()
        and np.issubdtype(faces.dtype, np.integer)
        and faces.min() >= 0
        and faces.max() < len(vertices),
        "Bad mesh",
    )
    n = len(vertices)
    u = faces.astype(np.int64, copy=False)
    v = np.roll(u, -1, axis=1)
    forward = np.sort((n * u + v).ravel())
    require(
        (np.diff(forward) > 0).all()
        and np.array_equal(forward, np.sort((n * v + u).ravel())),
        "Open or inconsistently oriented surface",
    )
    a, b, c = vertices[faces].transpose(1, 0, 2)
    cross = np.cross(b - a, c - a)
    areas = np.linalg.norm(cross, axis=1) * 0.5
    vol = float(np.einsum("ij,ij->", a, cross) / 6)
    require(vol > 0 and areas.min() > 0, "Inverted or degenerate geometry")
    return {
        "vertices": n,
        "triangles": len(faces),
        "volume_m3": vol,
        "area_m2": float(areas.sum()),
        "paired_edges": len(forward) // 2,
    }


def reconstruct(points, h, n=24, radius=DEFAULT_RADIUS):
    # Geometric union and nominal mass have different meanings. Never silently
    # rescale a support volume to match the mass of weakly compressible SPH.
    require(type(n) is int and n in (12, 24, 48, 64), "Unsupported spacing")
    comparison = layers(points, h, n, radius)
    vertices, faces = iso(*field(points, h, n, radius))
    geom = measure(vertices, faces)
    target = len(points) * h**3
    ref = comparison["union_m3"]
    require(ref > 0, "Unresolved columns")
    return (
        vertices,
        faces,
        geom
        | {
            "nominal_m3": target,
            "difference_nominal": geom["volume_m3"] / target - 1,
            "difference_columns": geom["volume_m3"] / ref - 1,
            "column_m3": ref,
            "support_components": comparison["components"],
            "multi_columns": comparison["multi_columns"],
            "samples": n,
        },
    )
