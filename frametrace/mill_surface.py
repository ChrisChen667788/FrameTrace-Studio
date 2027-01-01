"""One-way depth-integrated replay of mill_3d caches, in metres and seconds.

This is a separate, partially filled thought experiment. It cannot reconstruct
a free surface in the original fully flooded solver or change its contact law.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from math import exp, fsum, hypot, isclose, isfinite, pi, sqrt
from pathlib import Path

from .mill_3d import STIFFNESS, Carrier

G = 9.81
DRY = 1e-9


def _num(x, lo, hi):
    return type(x) in (float, int) and lo <= x <= hi and isfinite(x)


def _check(doc):
    if (
        not isinstance(doc, dict)
        or doc.get("schema") != "frametrace.mill3d.v1"
        or doc.get("calibrated") is not False
        or doc.get("fps") != 24
        or not _num(doc.get("radius"), 1, 1)
        or not _num(doc.get("axial_length"), 1, 1)
        or not isinstance(doc.get("frames"), list)
        or not 2 <= len(doc["frames"]) <= 288
        or not _num(doc.get("strain"), 0.001, 0.2)
    ):
        raise ValueError("需要 24 fps、半径与筒长均 1 m 的三维湿磨示例")
    events = doc.get("events")
    if not isinstance(events, list) or len(events) > 72:
        raise ValueError("缺少断键台账或事件数超限")
    cells = next((n for n in (8, 10, 12, 14) if doc.get("dx") == 2 / n), None)
    if cells is None:
        raise ValueError("无效源流格间距")
    lattice = Carrier(cells).xyz
    previous, identity = None, None
    cursor = 0
    last_time = -1.0
    for k, row in enumerate(doc["frames"]):
        if (
            not isinstance(row, dict)
            or not _num(row.get("t"), k / 24, k / 24)
            or not isinstance(row.get("particles"), list)
            or len(row["particles"]) != 54
            or not isinstance(row.get("fluid"), list)
            or len(row["fluid"]) != len(lattice)
            or not isinstance(row.get("bonds"), list)
        ):
            raise ValueError("缺少场数据或时码错位")
        grains = []
        for i, p in enumerate(row["particles"]):
            if (
                not isinstance(p, dict)
                or type(p.get("id")) is not int
                or p["id"] != i
                or p.get("kind") != ("ore" if i < 48 else "steel")
                or type(p.get("cluster")) is not int
                or p["cluster"] != (i // 4 if i < 48 else -1)
                or not _num(p.get("r"), 0.02, 0.09)
                or not _num(p.get("mass"), 1e-6, 40)
                or not all(_num(p.get(a), -1, 1) for a in ("x", "y", "z"))
                or hypot(p["x"], p["y"]) + p["r"] > 1.025
                or abs(p["z"]) + p["r"] > 0.525
            ):
                raise ValueError("无效粒元或壁面超限")
            grains.append((p["r"], p["mass"]))
        if identity is not None and identity != grains:
            raise ValueError("粒元尺寸或质量在回放时改变")
        identity = grains
        edges = set()
        for b in row["bonds"]:
            if (
                not isinstance(b, list)
                or len(b) != 2
                or any(type(i) is not int for i in b)
                or not 0 <= b[0] < b[1] < 48
                or b[0] // 4 != b[1] // 4
                or tuple(b) in edges
            ):
                raise ValueError("非法矿团连接")
            edges.add(tuple(b))
        if (previous is None and len(edges) != 72) or (
            previous is not None and edges - previous
        ):
            raise ValueError("连接丢失或断键重新生长")
        if previous is not None:
            lost = previous - edges
            while lost:
                if cursor >= len(events):
                    raise ValueError("断键缺少对应事件")
                event = events[cursor]
                if not isinstance(event, dict):
                    raise TypeError("无效断键事件")
                pair = event.get("pair")
                t = event.get("t")
                elongation = event.get("elongation")
                release = event.get("released_j")
                if (
                    not isinstance(pair, list)
                    or len(pair) != 2
                    or any(type(i) is not int for i in pair)
                    or tuple(pair) not in lost
                    or not _num(t, max(last_time, (k - 1) / 24 - 1e-12), k / 24)
                    or not _num(elongation, doc["strain"], 1.0)
                    or elongation <= doc["strain"]
                    or not _num(release, 0.0, 1e6)
                ):
                    raise ValueError("断键与时间、应变或粒元不符")
                rest = fsum(row["particles"][i]["r"] for i in pair)
                if not isclose(
                    release,
                    0.5 * STIFFNESS * (elongation * rest) ** 2,
                    rel_tol=1e-8,
                    abs_tol=1e-12,
                ):
                    raise ValueError("断键储能与伸长量不符")
                last_time = t
                lost.remove(tuple(pair))
                cursor += 1
        previous = edges
        points = []
        for q in row["fluid"]:
            if (
                not isinstance(q, list)
                or len(q) != 7
                or not all(_num(c, -1, 1) for c in q[:3])
                or hypot(q[0], q[1]) > 1
                or abs(q[2]) > 0.5
                or not all(_num(c, -3, 3) for c in q[3:6])
                or not _num(q[6], 1080, 1320)
            ):
                raise ValueError("流格状态无效")
            points.append(tuple(q[:3]))
        if lattice != points:
            raise ValueError("流格重复、缺失或错位")
    if cursor != len(events):
        raise ValueError("断键台账包含额外事件")


def _fragments(row):
    """Connectivity, mass and radius of gyration of the actual bonded aggregates."""
    ore = row["particles"][:48]
    neighbors = [set() for _ in ore]
    for i, j in row["bonds"]:
        neighbors[i].add(j)
        neighbors[j].add(i)
    seen = set()
    pieces = []
    for i in range(len(ore)):
        if i in seen:
            continue
        ids = {i}
        pending = [i]
        while pending:
            new = neighbors[pending.pop()] - ids
            pending.extend(new)
            ids.update(new)
        seen.update(ids)
        group = [ore[j] for j in sorted(ids)]
        mass = fsum(p["mass"] for p in group)
        cm = [fsum(p[a] * p["mass"] for p in group) / mass for a in "xyz"]
        # For a uniform solid sphere <r^2> = 3 r^2 / 5 about its centre.
        rg2 = (
            fsum(
                p["mass"]
                * (0.6 * p["r"] ** 2 + sum((p[a] - c) ** 2 for a, c in zip("xyz", cm)))
                for p in group
            )
            / mass
        )
        req = fsum(p["r"] ** 3 for p in group) ** (1 / 3)
        pieces.append(
            {"ids": sorted(ids), "kg": mass, "rg_ratio": sqrt(rg2 / 0.6) / req}
        )
    return pieces


def _flow_projection(fluid, level, x, z):
    # Smooth horizontal velocities on columns below the reference level.
    # One static four-nearest-column stencil per cell, no extrapolated waves.
    columns = {}
    for index, (cx, cy, cz, *_) in enumerate(fluid):
        if cy <= level:
            columns.setdefault((cx, cz), []).append(index)
    if not columns:
        raise ValueError("参照液位以下缺少流格")
    result = []
    for b in z:
        for a in x:
            close = sorted(
                ((a - cx) ** 2 + (b - cz) ** 2, (cx, cz)) for (cx, cz) in columns
            )[:4]
            weights = [1 / (d + 0.0025) for d, _ in close]
            total = fsum(weights)
            result.append(
                [
                    (k, w / (total * len(columns[c])))
                    for (_, c), w in zip(close, weights)
                    for k in columns[c]
                ]
            )
    return result


def _drive(fluid, projection):
    out = []
    for terms in projection:
        u = v = 0.0
        for k, w in terms:
            u += fluid[k][3] * w
            v += fluid[k][5] * w
        out.append((u, v))
    return out


def _solid(a, b, f, level, x, z, dx):
    # Distribute the submerged volume of each sphere relative to the still
    # reference plane to nearby columns. Normalize at the ends and at the wall.
    width = len(x)
    d = [0.0] * (width * len(z))
    nominal = 0.0
    for p, q in zip(a, b, strict=True):
        r = p["r"]
        cy = p["y"] + f * (q["y"] - p["y"])
        h = min(2 * r, max(0.0, level - cy + r))
        if not h:
            continue
        v = pi * h * h * (r - h / 3)
        nominal += v
        cx = p["x"] + f * (q["x"] - p["x"])
        cz = p["z"] + f * (q["z"] - p["z"])
        size = max(2.4 * r, 2.25 * dx)
        weights = []
        for j in range(
            max(0, int((cz + 0.5 - size) / dx)),
            min(len(z), int((cz + 0.5 + size) / dx) + 1),
        ):
            z2 = (z[j] - cz) ** 2
            for i in range(
                max(0, int((cx + 1 - size) / dx)),
                min(width, int((cx + 1 + size) / dx) + 1),
            ):
                w = 1 - ((x[i] - cx) ** 2 + z2) / size**2
                if w > 0 and x[i] ** 2 + level**2 < 1:
                    weights.append((width * j + i, w * w))
        if not weights:
            raise ArithmeticError("排液核超界")
        scale = v / (fsum(w for _, w in weights) * dx**2)
        for index, w in weights:
            d[index] += w * scale
    if abs(fsum(d) * dx**2 - nominal) > 1e-12:
        raise ArithmeticError("排液体积未闭合")
    return d


def _step(h, floor, faces, flux, drive, dx, dt):
    eta = [b + d for b, d in zip(floor, h)]
    out = [0.0] * len(h)
    peak = 0.0
    fade = exp(-1.6 * dt)
    for m, (i, j, axis) in enumerate(faces):
        # Local inertial pressure term over the wetted part of an interface.
        depth = max(eta[i], eta[j]) - max(floor[i], floor[j])
        if depth <= DRY:
            flux[m] = 0.0
            continue
        u = 0.5 * (drive[i][axis] + drive[j][axis])
        q = (
            fade * (flux[m] - dt / dx * G * depth * (eta[j] - eta[i]))
            + (1 - fade) * depth * u
        )
        flux[m] = q
        out[i if q > 0 else j] += abs(q) * dt / dx
        peak = max(peak, depth)
    # All outbound edges draw from the same beginning-of-step inventory.
    limit = [min(1.0, d / need) if need > 0 else 1.0 for d, need in zip(h, out)]
    for m, (i, j, _) in enumerate(faces):
        q = flux[m]
        q *= limit[i if q > 0 else j]
        flux[m] = q
        v = q * dt / dx
        h[i] -= v
        h[j] += v
    if min(h) < -1e-12 or max(h) > 1 or any(not isfinite(v) for v in h):
        raise ArithmeticError("负液深或状态越界")
    for i, d in enumerate(h):
        if d < 0:
            h[i] = 0.0
    return sqrt(2 * G * peak) * dt / dx


def solve(cache, *, nx=48, level=-0.48):
    """Height matrices are absolute y, addressed [z-row][x-column]."""
    _check(cache)
    if (
        type(nx) is not int
        or nx % 2
        or not 16 <= nx <= 64
        or not _num(level, -0.65, -0.28)
    ):
        raise ValueError("需要 16–64 偶数列和 −0.65 至 −0.28 m 参照液位")
    nz = nx // 2
    dx = 2 / nx
    x = [-1 + (i + 0.5) * dx for i in range(nx)]
    z = [-0.5 + (j + 0.5) * dx for j in range(nz)]
    bed = [-sqrt(1 - c * c) for c in x]
    bottom = bed * nz
    rows = cache["frames"]
    start = rows[0]["particles"]
    offset = _solid(start, start, 0, level, x, z, dx)
    h = [max(0.0, level - b - s) for b, s in zip(bottom, offset)]
    v0 = fsum(h) * dx**2
    faces = [(k, k + 1, 0) for k in range(nx * nz) if k % nx + 1 < nx]
    faces.extend((k, k + nx, 1) for k in range(nx * (nz - 1)))
    flux = [0.0] * len(faces)
    projection = _flow_projection(rows[0]["fluid"], level, x, z)
    substeps = int(sqrt(2 * G) / (24 * 0.56 * dx)) + 1
    dt = 1 / (24 * substeps)
    drift = cfl = wave = 0.0
    result = []
    prior_drive = None
    for k, row in enumerate(rows):
        next_drive = _drive(row["fluid"], projection)
        if k:
            for step in range(substeps):
                f = (step + 1) / substeps
                offset = _solid(
                    rows[k - 1]["particles"], row["particles"], f, level, x, z, dx
                )
                floor = [b + d for b, d in zip(bottom, offset)]
                drive = [
                    (a + f * (c - a), b + f * (d - b))
                    for (a, b), (c, d) in zip(prior_drive, next_drive)
                ]
                courant = _step(h, floor, faces, flux, drive, dx, dt)
                drift = max(drift, abs(fsum(h) * dx**2 / v0 - 1))
                cfl = max(cfl, courant)
                if (
                    drift > 1e-9
                    or cfl >= 0.8
                    or any(b + d > 0 for b, d in zip(floor, h))
                ):
                    raise ArithmeticError("液量、波速或筒壁检查失败")
        prior_drive = next_drive
        y = [b + s + d for b, s, d in zip(bottom, offset, h)]
        wave = max(
            wave, max((abs(a - level) for a, b in zip(y, h) if b > DRY), default=0.0)
        )
        pieces = _fragments(row)
        result.append(
            {
                "t": row["t"],
                "y": [y[j * nx : (j + 1) * nx] for j in range(nz)],
                "solid_displacement_m3": fsum(offset) * dx**2,
                "liquid_m3": fsum(h) * dx**2,
                "components": pieces,
            }
        )
    return {
        "schema": "frametrace.mill-surface.v1",
        "calibrated": False,
        "feedback": False,
        "limits": [
            "one-way replay of flooded cache",
            "local inertia without advection",
            "fixed reference immersion",
            "synthetic bonds",
        ],
        "x": x,
        "z": z,
        "bed": bed,
        "dx": dx,
        "fps": 24,
        "level": level,
        "strain": cache["strain"],
        "frames": result,
        "stats": {
            "volume_m3": v0,
            "peak_relative_volume_error": drift,
            "max_wave_cfl": cfl,
            "max_wet_excursion_m": wave,
            "initial_pieces": len(result[0]["components"]),
            "final_pieces": len(result[-1]["components"]),
            "broken_bonds": len(rows[0]["bonds"]) - len(rows[-1]["bonds"]),
            "substeps": substeps,
        },
    }


def compare_assay(cache, raw):
    """Compare against a recorded equivalent-volume size distribution, without fitting."""
    _check(cache)
    fields = ["t_s", "cut_mm", "sample_kg", "passing_kg"]
    lines = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
    if lines.fieldnames != fields:
        raise ValueError("试验表头或单位不符")
    rows = []
    last = None
    samples = {}
    for line in lines:
        if (
            len(rows) >= 512
            or len(line) != len(fields)
            or None in line
            or any(v is None for v in line.values())
        ):
            raise ValueError("试验行或列数异常")
        t, cut, sample, passing = (float(line[k]) for k in fields)
        if not (
            _num(t, 0.0, cache["frames"][-1]["t"] + 1e-8)
            and _num(cut, 0.01, 2000.0)
            and _num(sample, 1e-9, 1e6)
            and _num(passing, 0.0, sample)
        ):
            raise ValueError("试验质量、粒径或时刻错误")
        index = round(t * 24)
        if abs(t - index / 24) > 1e-7:
            raise ValueError("请提供与求解帧对齐的观测时刻")
        if last is not None:
            k, d, m, v = last
            if index < k or (index == k and (cut <= d or sample != m or passing < v)):
                raise ValueError("同一时刻需同一试样、升序粒径和非递减累计通过量")
        last = index, cut, sample, passing
        if index not in samples:
            row = cache["frames"][index]
            parts = _fragments(row)
            samples[index] = [
                (
                    2000
                    * fsum(row["particles"][i]["r"] ** 3 for i in a["ids"]) ** (1 / 3),
                    a["kg"],
                )
                for a in parts
            ]
        sizes = samples[index]
        predicted = fsum(
            m for d, m in sizes if d < cut or isclose(d, cut, rel_tol=1e-12)
        ) / fsum(m for d, m in sizes)
        rows.append(
            {
                "frame": index,
                "cut_mm": cut,
                "reported_fraction": passing / sample,
                "proxy_fraction": predicted,
                "signed_error": predicted - passing / sample,
            }
        )
    if not rows:
        raise ValueError("空试验表")
    return {
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "calibrated": False,
        "verified_source": False,
        "metric": "volume-equivalent diameter, cumulative mass fraction <= cut",
        "rows": rows,
        "mean_abs_error": fsum(abs(r["signed_error"]) for r in rows) / len(rows),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cache", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--nx", type=int, default=48)
    p.add_argument("--level", type=float, default=-0.48)
    p.add_argument(
        "--assay", type=Path, help="外部等体积粒径观测 CSV，仅比较，不拟合参数"
    )
    args = p.parse_args()
    if args.dest.exists() or args.dest.is_symlink():
        p.error("输出路径已存在")
    raw = args.cache.read_bytes()
    cache = json.loads(raw)
    assay = compare_assay(cache, args.assay.read_bytes()) if args.assay else None
    doc = solve(cache, nx=args.nx, level=args.level)
    if assay is not None:
        doc["assay_comparison"] = assay
    doc["source_sha256"] = hashlib.sha256(raw).hexdigest()
    data = json.dumps(doc, allow_nan=False, separators=(",", ":")).encode()
    with args.dest.open("xb") as out:
        out.write(data)
    print(
        json.dumps(
            dict(sha256=hashlib.sha256(data).hexdigest(), **doc["stats"]), indent=2
        )
    )


if __name__ == "__main__":
    main()
