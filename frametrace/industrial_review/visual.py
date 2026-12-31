"""Monochrome-safe material routing and camera-facing disc tracking."""

import math

from ..advisor.plant import plant_disc, plant_screen
from .common import fields, ident, integer, items, need, number, outcome


def screen(d):
    fields(d, "screen orientation colour frames")
    s = d["screen"]
    n = integer(d["frames"], 2, 120)
    colour = d["colour"]
    need(
        type(colour) is bool and d["orientation"] in ("portrait", "landscape"),
        "请指定版式和颜色模式",
    )
    # Limit the density of one view, never silently drop samples.
    fields(s, "aperture_mm guard_mm grains")
    rows = items(s["grains"], 8)
    for row in rows:
        fields(row, "id size_mm mass_g branch")
    # The original evaluator expects a proposed branch even for unresolved
    # particles. A withheld label is valid only inside the review band.
    withheld = {ident(row["id"]) for row in rows if row["branch"] == "review"}
    audit = plant_screen(
        dict(
            s,
            grains=[
                dict(row, branch="over") if row["id"] in withheld else row
                for row in rows
            ],
        )
    )
    need(withheld <= set(audit["review"]), "仅允许临界粒径保留待审标签")
    expected = {q["grain"]: q["expected"] for q in audit["mislabeled"]}
    narrow = d["orientation"] == "portrait"
    w, h = (360, 640) if narrow else (640, 360)
    gate = (w * 0.26, h * 0.33)
    top = (w * 0.85, h * 0.33)
    bottom = (w * 0.26, h * 0.80)
    pending = (w * 0.74, h * 0.80)
    labels = {"over": "筛上", "under": "筛下", "review": "临界"}
    hues = {"over": "#fac574", "under": "#73e0dc", "review": "#bccae5"}
    types = {"over": "square", "under": "circle", "review": "diamond"}
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#122132"/>',
        f'<g stroke="#8a9eb8" stroke-width="2" fill="none"><path d="M{top[0] - 8} {top[1] - 7}l8 7 -8 7 M{top[0]} {top[1]}H{gate[0]}V{bottom[1]}m-7 -9 7 9 7 -9"/></g>',
    ]
    particles = []
    for path, label in labels.items():
        color = hues[path] if colour else "#ffffff"
        x, y = {"over": top, "under": bottom, "review": pending}[path]
        svg.append(
            f'<text x="{x}" y="{y + 78 if path == "over" else y + 42}" font-size="15" font-family="sans-serif" fill="{color}" text-anchor="middle">{label}</text>'
        )
        members = [
            g
            for g in s["grains"]
            if (
                "review"
                if g["id"] in audit["review"]
                else expected.get(g["id"], g["branch"])
            )
            == path
        ]
        for i, g in enumerate(members):
            delta = 16 * (i - (len(members) - 1) / 2)
            if path == "over":
                a = (gate[0] + 14, gate[1] + delta)
                b = (x - 18, y + delta)
            elif path == "under":
                a = (gate[0] + delta, gate[1] + 14)
                b = (x + delta, y - 18)
            else:
                a = b = (pending[0] + delta, pending[1])
            points = [
                [u + (v - u) * f / (n - 1) for u, v in zip(a, b)] for f in range(n)
            ]
            radius = 3 + 3 * min(1, g["size_mm"] / (2 * s["aperture_mm"]))
            particles.append(
                {
                    "grain": g["id"],
                    "branch": path,
                    "shape": types[path],
                    "size_mm": g["size_mm"],
                    "radius_px": radius,
                    "xy_px": points,
                }
            )
            shape = (
                f'<circle r="{radius}"/>'
                if path == "under"
                else (
                    f'<rect x="{-radius}" y="{-radius}" width="{2 * radius}" height="{2 * radius}"'
                    + (' transform="rotate(45)"' if path == "review" else "")
                    + "/>"
                )
            )
            svg.append(
                f'<g id="grain-{g["id"]}" transform="translate({b[0]} {b[1]})" fill="{color}"><title>{g["id"]} · {g["size_mm"]} mm · {label}</title>{shape}</g>'
            )
    issues = []
    if audit["mislabeled"]:
        issues.append("粒号误标，图层仅展示建议方向")
    if audit["review"]:
        issues.append("临界粒子静置待审，未分配支路")
    return outcome(
        issues,
        uncertain=bool(audit["review"]),
        audit=audit,
        markers=particles,
        viewport=[w, h],
        svg="".join(svg) + "</svg>",
        scope="理想教学筛分。静图给出末帧，坐标按粒号逐帧导出，尺寸仅作相对编码。",
    )


def disc(d):
    fields(
        d,
        "disc sectors turn_deg stop_at occluded subtitles observations camera fixed_blade_deg",
    )
    track = d["disc"]
    fields(track, "sector phases")
    for row in items(track["phases"], 6, 6):
        fields(row, "start end sector phase vacuum blow scrape")
    audit = plant_disc(track)
    if not audit["ok"]:
        return outcome(audit["issues"], frames=[], occluded=[], audit=audit)
    names = [ident(x) for x in items(d["sectors"], 64, 2)]
    target = track["sector"]
    need(len(set(names)) == len(names) and target in names, "重复或缺失滤扇代号")
    camera = ident(d["camera"])
    start, end = track["phases"][0]["start"], track["phases"][-1]["end"]
    need(end - start <= 2400, "单次最多 2400 帧")
    stop = integer(d["stop_at"], start + 1, end - 1)
    turn = number(d["turn_deg"], -3600, 3600)
    blade = number(d["fixed_blade_deg"], -360, 360)
    blocked = {integer(t, start, end - 1) for t in items(d["occluded"], end - start, 0)}
    need(len(blocked) == len(d["occluded"]), "遮挡帧重复")
    cues = audit["expected_cues"]
    need(
        type(d["subtitles"]) is dict and set(d["subtitles"]) == set(cues),
        "缺失或多余的阶段字幕",
    )
    issues = []
    for phase, t in cues.items():
        observed = integer(d["subtitles"][phase], start, end - 1)
        if abs(t - observed) > 1:
            issues.append(
                {"frame": t, "kind": "subtitle", "phase": phase, "error": observed - t}
            )
    labels = {}
    for r in items(d["observations"], end - start, 0):
        fields(r, "frame sector")
        t = integer(r["frame"], start, end - 1)
        need(t not in labels, "重复审片记录")
        labels[t] = ident(r["sector"])
    frames = []
    first = 360 * names.index(target) / len(names)
    scrape = cues["scrape"]
    sector_half = 180 / len(names)
    coverage = 0
    for phase in track["phases"]:
        for t in range(phase["start"], phase["end"]):
            a = (first + turn * min(1, (t - start) / (stop - start))) % 360
            rad = math.radians(a)
            xy = [math.cos(rad), math.sin(rad)]
            obscured = t in blocked
            if obscured and t in labels:
                issues.append({"frame": t, "kind": "occluded_label"})
            if not obscured:
                if t not in labels:
                    issues.append({"frame": t, "kind": "missing_observation"})
                elif labels[t] != target:
                    issues.append({"frame": t, "kind": "identity", "found": labels[t]})
                else:
                    coverage += 1
            if phase["scrape"] and abs((blade - a + 180) % 360 - 180) > sector_half:
                issues.append({"frame": t, "kind": "blade_misaligned"})
            frames.append(
                {
                    "frame": t,
                    "part": target,
                    "angle_deg": a,
                    "camera": camera,
                    "phase": phase["phase"],
                    "tracking_xy": xy,
                    "arrow_xy": None if obscured else xy,
                    "label": None if obscured else target,
                    "fixed_blade_deg": blade,
                }
            )
    if len(blocked) == end - start:
        issues.append({"frame": scrape, "kind": "all_obscured"})
    return outcome(
        issues,
        uncertain=coverage + len(blocked) < end - start or coverage == 0,
        frames=frames,
        occluded=sorted(blocked),
        observed_match=coverage,
        audit=audit,
        scope="正视平面、均匀扇区，逆时针为正。逐帧核查提供的可见性与身份标记，不判读真实图像。",
    )
