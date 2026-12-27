from .v200 import form, field, number, nums, need, dump
from .v209 import assembly_field, resolve
from itertools import product
from html import escape

SPEC = form(
    "爆炸与复位图",
    "按投影轴排序分解。图中每个标签对应一件实体，间距为附加平移。复位纯平移记录可下载。",
    assembly_field(),
    field("axis", "拆分轴", "select", "Z", options=["X", "Y", "Z"]),
    number("gap", "分离步长 mm", 30, 0.1, 500),
)


def project(pt):
    x, y, z = pt
    return 0.8660254 * (x - y), 0.5 * (x + y) - z


def corners(item):
    return [
        [v + s * a / 2 for v, a, s in zip(item["pos"], item["size"], sign)]
        for sign in product((-1, 1), repeat=3)
    ]


def panel(items, cx, title):
    coords = [project(pt) for item in items for pt in corners(item)]
    x, y = zip(*coords)
    scale = min(445 / (max(x) - min(x)), 360 / (max(y) - min(y)))

    def screen(pos):
        u, v = project(pos)
        return cx + scale * (u - (max(x) + min(x)) / 2), 286 + scale * (
            v - (max(y) + min(y)) / 2
        )

    result = f'<text x="{cx - 214}" y="56" font-size="19" fill="#91e3d0">{title}</text>'
    for item in sorted(items, key=lambda i: sum(i["pos"])):
        points = [screen(p) for p in corners(item)]
        for face, c in [
            ([2, 6, 7, 3], "#456176"),
            ([4, 5, 7, 6], "#243749"),
            ([1, 3, 7, 5], "#82acbf"),
        ]:
            edges = " ".join("%.3f,%.3f" % points[n] for n in face)
            result += f'<polygon points="{edges}" fill="{c}" stroke="#b5d2dd" stroke-width="1.1"/>'
    for item in items:
        u, v = screen(item["pos"])
        result += f'<text x="{u}" y="{v}" text-anchor="middle" paint-order="stroke" stroke="#112430" stroke-width="3" fill="#ecfaff">{escape(item["id"][:12])}</text>'
    return result


def run(ctx, d):
    items = resolve(d["parts"])
    need(
        d["axis"] in ("X", "Y", "Z") and len(items) > 1, "请选 X、Y 或 Z 和至少两个实例"
    )
    axis = "XYZ".index(d["axis"])
    gap = nums(d["gap"], 0.1, 500)
    separated = []
    rows = []
    records = []
    for i, item in enumerate(sorted(items, key=lambda p: p["pos"][axis])):
        pos = item["pos"].copy()
        offset = i * gap
        pos[axis] += offset
        separated.append(dict(item, pos=pos))
        inverse = [0, 0, 0]
        inverse[axis] = -offset
        records.append(
            dict(id=item["id"], home=item["pos"], exploded=pos, restore=inverse)
        )
        rows.append(
            {"实例": item["id"], "轴": d["axis"], "移出 mm": offset, "复位 mm": -offset}
        )
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="550" viewBox="0 0 1120 550" font-family="system-ui,sans-serif" font-size="12"><rect width="1120" height="550" fill="#101b25"/><path d="M560 25V525" stroke="#394856"/>'
    svg += (
        panel(items, 280, "01　原位 · 外接盒")
        + panel(separated, 840, "02　分解 · 外接盒")
        + "</svg>"
    )
    (ctx.out / "exploded.svg").write_text(svg)
    dump(ctx, "positions.json", dict(axis=d["axis"], unit="mm", instances=records))
    return dict(
        summary=f"{len(items)} 个实例保留独立原位与复位向量",
        rows=rows,
        data=dict(instances=records),
        warnings=["布局图按两侧分别适配，圆管也用外接盒表示。未模拟真实拆卸路径。"],
    )
