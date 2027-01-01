"""CPU reprojection against exported assembly geometry. No raster changes to production."""

import math
from dataclasses import dataclass

import numpy as np

from .cg_field import require
from .fusion import NAMES, moment

GROUPS = ("static", "drum", "shell", "drive")
NEAR = 0.05


def rigid(value):
    m = np.asarray(value, dtype=float).reshape(4, 4)
    require(
        np.isfinite(m).all()
        and np.allclose(m[3], (0, 0, 0, 1), atol=1e-8)
        and np.allclose(m[:3, :3].T @ m[:3, :3], np.eye(3), atol=1e-5)
        and np.linalg.det(m[:3, :3]) > 0,
        "镜头或部件矩阵非刚体",
    )
    return m


def pose(frame, name):
    require(name in GROUPS, "未知装配层")
    part = {"shell": "drum", "drive": "drive", "drum": "drum"}.get(name)
    model = np.eye(4) if part is None else rigid(frame[part])
    # Blender local camera forward is -Z, image y grows downwards.
    return np.diag([1, -1, -1, 1]) @ np.linalg.inv(rigid(frame["camera"])) @ model


def lens(frame, w, h):
    require(
        w >= h > 0 and math.isfinite(frame["lens"]) and 1 <= frame["lens"] <= 1200,
        "焦距或画幅异常",
    )
    f = frame["lens"] * w / 36
    return np.array([[f, 0, (w - 1) / 2], [0, f, (h - 1) / 2], [0, 0, 1.0]])


def project(tris, transform):
    require(np.isfinite(tris).all(), "网格存在非有限点")
    return tris @ transform[:3, :3].T + transform[:3, 3]


def clip(tris, near=NEAR):
    """Clip a triangle soup at z=near. A cut quad yields two triangles."""
    require(near > 0, "近面无效")
    good = tris[:, :, 2] >= near
    accepted = good.all(axis=1)
    yield tris[accepted]
    # Most triangles never intersect the near plane.
    for idx in np.flatnonzero(~accepted & good.any(axis=1)):
        poly = []
        points = tris[idx]
        for i, b in enumerate(points):
            a = points[i - 1]
            if good[idx, i - 1] != good[idx, i]:
                poly.append(a + (b - a) * ((near - a[2]) / (b[2] - a[2])))
            if good[idx, i]:
                poly.append(b)
        yield np.array([[poly[0], poly[j - 1], poly[j]] for j in range(2, len(poly))])


def raster(depth, triangles, K, budget=350000):
    """Perspective-correct z minima, in bounded batches of candidate pixel centres."""
    h, w = depth.shape
    require(depth.flags.c_contiguous and budget >= w * h, "分块容量或深度缓冲异常")
    p = triangles @ K.T
    xy = p[:, :, :2] / p[:, :, 2:]
    lo = np.ceil(xy.min(axis=1)).clip((0, 0), (w, h)).astype(int)
    hi = np.floor(xy.max(axis=1)).clip((-1, -1), (w - 1, h - 1)).astype(int)
    size = np.maximum(0, hi - lo + 1)
    counts = size[:, 0] * size[:, 1]
    end = np.cumsum(counts)
    start = 0
    while start < len(end):
        base = end[start - 1] if start else 0
        stop = int(np.searchsorted(end, base + budget, side="right"))
        ids = np.repeat(np.arange(start, stop), counts[start:stop])
        start = stop
        if not len(ids):
            continue
        offset = np.arange(base, end[stop - 1]) - end[ids] + counts[ids]
        y, x = np.divmod(offset, size[ids, 0])
        x += lo[ids, 0]
        y += lo[ids, 1]
        a, b, c = xy[ids].transpose(1, 2, 0)
        u, v = b - a, c - a
        dx, dy = x - a[0], y - a[1]
        det = u[0] * v[1] - u[1] * v[0]
        valid = np.abs(det) > 1e-10
        det[~valid] = 1
        s = (dx * v[1] - dy * v[0]) / det
        t = (dy * u[0] - dx * u[1]) / det
        keep = valid & (s >= -1e-8) & (t >= -1e-8) & (s + t <= 1 + 1e-8)
        z = p[ids[keep], :, 2]
        s, t = s[keep], t[keep]
        hit = 1 / ((1 - s - t) / z[:, 0] + s / z[:, 1] + t / z[:, 2])
        np.minimum.at(depth.ravel(), y[keep] * w + x[keep], hit)


@dataclass
class Surface:
    depth: np.ndarray
    labels: np.ndarray


def merge(surf, layer, label):
    update = layer < surf.depth
    surf.labels[update] = label
    surf.depth[update] = layer[update]


def mesh_table(folder):
    from .cg_phase_assembly import read
    from .fusion import sha

    counts = read(folder / "triangles.json")
    require(set(counts) == set(GROUPS), "缺装配层")
    pins = {}
    for key, count in counts.items():
        file = folder / (key + ".bin")
        require(
            type(count) is int
            and 0 < count <= 10_000_000
            and not file.is_symlink()
            and file.is_file()
            and file.stat().st_size == count * 132,
            "网格步距或数量不符",
        )
        pins[key] = sha(file)
    return counts, pins


def surface(folder, counts, frame, shape):
    h, w = shape
    require(0 < h <= w <= 960, "只允许检查用分辨率")
    K = lens(frame, w, h)
    result = Surface(np.full(shape, np.inf), np.full(shape, -1, dtype="i1"))
    for label, key in enumerate(GROUPS):
        buf = np.full(shape, np.inf)
        M = pose(frame, key)
        with (folder / (key + ".bin")).open("rb") as f:
            for i in range(0, counts[key], 16384):
                n = min(16384, counts[key] - i)
                tris = np.fromfile(f, dtype="<f4", count=n * 33).reshape(n, 3, 11)[
                    :, :, :3
                ]
                for batch in clip(project(tris, M)):
                    if len(batch):
                        raster(buf, batch, K, max(w * h, 350000))
            require(not f.read(1), "网格读取期间增长")
        merge(result, buf, label)
    return result


def unproject(indices, z, K):
    y, x = indices
    return np.column_stack([x, y, np.ones_like(y)]) @ np.linalg.inv(K).T * z[:, None]


def reprojection(a, b, target):
    """For every visible target sample find the corresponding source pixel."""
    require(
        a["frame"] + 1 == b["frame"]
        and a["view"]
        == b["view"]
        == NAMES[moment(b["frame"])[0]]
        == NAMES[moment(a["frame"])[0]],
        "禁止跨机位重投影",
    )
    h, w = target.depth.shape
    source = lens(a, w, h)
    dest = lens(b, w, h)
    coords = np.full((h, w, 3), -1.0)
    for i, k in enumerate(GROUPS):
        at = np.where(target.labels == i)
        if not len(at[0]):
            continue
        v = unproject(at, target.depth[at], dest)
        xyz = project(v, pose(a, k) @ np.linalg.inv(pose(b, k))) @ source.T
        valid = xyz[:, 2] >= NEAR
        xyz[valid, :2] /= xyz[valid, 2:]
        xyz[~valid] = -1
        coords[at] = xyz
    return coords


def visible(source, target, coords, *, relative=0.015, absolute=0.004):
    h, w = source.depth.shape
    x, y, z = coords.transpose(2, 0, 1)
    inside = (
        (x >= -1e-6)
        & (y >= -1e-6)
        & (x <= w - 1 + 1e-6)
        & (y <= h - 1 + 1e-6)
        & (z >= NEAR)
    )
    # Reject occluded taps of the actual bilinear footprint, not just the nearest pixel.
    inside &= target.labels >= 0
    for ix, iy, weight in taps(x, y, w, h):
        same = source.labels[iy, ix] == target.labels
        dz = np.abs(z - source.depth[iy, ix])
        inside &= (weight == 0) | (same & (dz <= absolute + relative * z))
    return inside


def taps(x, y, w, h):
    x = x.clip(0, w - 1)
    y = y.clip(0, h - 1)
    x = np.where(abs(x - np.rint(x)) < 1.0e-8, np.rint(x), x)
    y = np.where(abs(y - np.rint(y)) < 1.0e-8, np.rint(y), y)
    i, j = x.astype(int), y.astype(int)
    k, l = np.minimum(i + 1, w - 1), np.minimum(j + 1, h - 1)
    dx, dy = x - i, y - j
    return (
        (i, j, (1 - dx) * (1 - dy)),
        (i, l, (1 - dx) * dy),
        (k, j, dx * (1 - dy)),
        (k, l, dx * dy),
    )


def sample(src, coords):
    h, w = src.shape[:2]
    x, y = coords[:, :, :2].transpose(2, 0, 1)
    return sum(src[j, i] * wt[:, :, None] for i, j, wt in taps(x, y, w, h))


def loss_mask(source, target):
    require(source.shape == target.shape, "画幅变化")
    return ((source > 20) & (target <= 8)), ((source < 235) & (target >= 248))


def motion(coords, mask):
    y, x = np.where(mask)
    if not len(y):
        return None
    delta = coords[y, x, :2] - np.stack([x, y], axis=1)
    dist = np.linalg.norm(delta, axis=1)
    return {
        "p50_px": float(np.median(dist)),
        "p95_px": float(np.percentile(dist, 95)),
        "flow_xy": np.median(delta, axis=0).tolist(),
    }
