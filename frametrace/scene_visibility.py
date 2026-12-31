"""Nominal sight lines computed from the engineering inputs, not a model's claims."""

from __future__ import annotations

from math import cos, dist, hypot, radians, sin, sqrt, tau


def openings(step, d):
    if step == 401:
        return [
            (
                d["pcd"] * 0.5 * cos(tau * i / d["count"]),
                d["pcd"] * 0.5 * sin(tau * i / d["count"]),
            )
            for i in range(d["count"])
        ], d["hole"] * 0.5
    if step == 404:
        return [
            (
                (j + 0.5 * (i % 2) - (d["columns"] - 0.5) / 2) * d["pitch"],
                (i - (d["rows"] - 1) / 2) * d["row_pitch"],
            )
            for i in range(d["rows"])
            for j in range(d["columns"])
        ], d["bore"] * 0.5
    raise ValueError("未定义此工件的特征")


def sightlines(step, d, pose, width=1920):
    """Top centers and sampled bottom disc rays. Coordinates relative to base in mm."""
    centers, r = openings(step, d)
    h = d["plate"]
    # 404 uses height for the in-plane Y dimension. Only the neck of
    # 401 extends above the plate.
    height = d["height"] if step == 401 else h
    eye = [1000 * v for v in pose["position"]]
    if eye[2] <= height:
        raise ValueError("机位必须高于工件顶部")

    def at(p, z):
        f = (z - p[2]) / (eye[2] - p[2])
        return [p[k] + f * (eye[k] - p[k]) for k in range(2)]

    def clear(p):
        if step == 404:
            return True
        # A ray entering the outside of the neck is blocked, even if it
        # eventually emerges in the hollow bore.
        a, b = at(p, h), at(p, height)
        x, y = b[0] - a[0], b[1] - a[1]
        t = max(0, min(1, -(a[0] * x + a[1] * y) / max(1e-18, x * x + y * y)))
        return hypot(a[0] + t * x, a[1] + t * y) > d["neck"] / 2

    az = radians(pose["azimuth"])
    el = radians(pose["elevation"])

    def uv(p):
        x, y, z = [a - b for a, b in zip(p, eye, strict=True)]
        w = cos(az) * x + sin(az) * y
        depth = (-sin(az) * x + cos(az) * y) * cos(el) - sin(el) * z
        v = (-sin(az) * x + cos(az) * y) * sin(el) + cos(el) * z
        scale = width * pose["lens"] / 36 / depth
        return w * scale, v * scale

    def short_axis(x, y):
        # Orthogonal diameters projected to a local ellipse approximation.
        a, b = [
            u - v for u, v in zip(uv((x + r, y, h)), uv((x - r, y, h)), strict=True)
        ]
        c, e = [
            u - v for u, v in zip(uv((x, y + r, h)), uv((x, y - r, h)), strict=True)
        ]
        s = a * a + b * b + c * c + e * e
        return sqrt(max(0, (s - sqrt(max(0, s * s - 4 * (a * e - b * c) ** 2))) / 2))

    offsets = [
        (a * r / 10, b * r / 10)
        for a in range(-9, 10)
        for b in range(-9, 10)
        if a * a + b * b < 100
    ]
    seen = []
    axis = []
    visible = 0
    for i, (x, y) in enumerate(centers):
        if clear((x, y, h)):
            seen.append(i + 1)
            axis.append(short_axis(x, y))
        for u, v in offsets:
            p = (x + u, y + v, 0)
            if dist((x, y), at(p, h)) < r and clear(p):
                visible += 1
    return {
        "holes": len(centers),
        "visible_centers": len(seen),
        "visible_ids": seen,
        "min_minor_px": round(min(axis, default=0), 2),
        "bottom_visible_pct": round(100 * visible / (len(centers) * len(offsets)), 2),
    }


def visibility_track(step, dimensions, poses, width=1920):
    """All timeline poses, including unrendered ones. This is not video recognition."""
    if len(poses) != 72 or any(p["frame"] != i for i, p in enumerate(poses, 1)):
        raise ValueError("需要顺序完整的 72 帧相机路径")
    rows = []
    longest = run = 0
    for p in poses:
        view = sightlines(step, dimensions, p, width)
        clear = view["visible_centers"] == view["holes"]
        readable = clear and view["bottom_visible_pct"] >= 50
        run = run + 1 if readable else 0
        longest = max(longest, run)
        rows.append(
            {"frame": p["frame"], "all_centers": clear, "half_exit": readable, **view}
        )
    return {
        "projection_width": width,
        "all_centers_frames": sum(x["all_centers"] for x in rows),
        "half_exit_frames": sum(x["half_exit"] for x in rows),
        "longest_half_exit_frames": longest,
        "poses": rows,
    }
