"""Registered DXF planar profiles with explicit two-view recess traces, mm."""

import math
import re

from ..production import expect, need, real
from .drawing import DEC, HEAD, split

# No default for real drawings. Demo limits are a local, synthetic instruction.
DEMO_FIT = [
    {
        "source": "DEMO-FIT-REV-A",
        "fit": "H7",
        "above": 6,
        "up_to": 10,
        "lower_um": 0,
        "upper_um": 15,
    }
]


def demo():
    rows = [
        (0, "SECTION"),
        (2, "HEADER"),
        (9, "$INSUNITS"),
        (70, 4),
        (0, "ENDSEC"),
        (0, "SECTION"),
        (2, "ENTITIES"),
    ]

    def entity(layer, kind, *columns):
        rows.extend([(0, kind), (8, layer), *columns])

    def path(layer, a, b):
        entity(layer, "LINE", (10, a[0]), (20, a[1]), (11, b[0]), (21, b[1]))

    def arc(layer, x, y, r, a, b):
        entity(layer, "ARC", (10, x), (20, y), (40, r), (50, a), (51, b))

    def note(x, y, s):
        entity("NOTES", "TEXT", (10, x), (20, y), (40, 2), (1, s))

    def leader(x, y, s):
        entity("NOTES", "LEADER", (76, 2), (10, x), (20, y), (10, x + 6), (20, y + 8))
        note(x + 6, y + 8, s)

    for j, label in enumerate(
        [
            "图号 FT-MV101",
            "修订 B",
            "投影法 第三角法",
            "比例 1:1",
            "单位 mm",
            "板厚 16±0.05",
        ]
    ):
        note(142, 82 - 7 * j, label)
    # Deliberately shuffled entities, one reversed line and one inward arc.
    for a, b in [
        ((110, 0), (10, 0)),
        ((120, 10), (120, 70)),
        ((110, 80), (72, 80)),
        ((48, 80), (10, 80)),
        ((0, 70), (0, 10)),
    ]:
        path("PROFILE", a, b)
    for x, y, r, a, b in [
        (110, 10, 10, 270, 0),
        (110, 70, 10, 0, 90),
        (10, 70, 10, 90, 180),
        (10, 10, 10, 180, 270),
        (60, 80, 12, 180, 0),
    ]:
        arc("PROFILE", x, y, r, a, b)
    for layer, w, x, y in [("FRONT", 120, 0, -38), ("RIGHT", 80, 142, -38)]:
        entity(
            layer,
            "LWPOLYLINE",
            (90, 4),
            (70, 1),
            *[
                (k, v)
                for a, b in [(x, y), (x + w, y), (x + w, y + 16), (x, y + 16)]
                for k, v in [(10, a), (20, b)]
            ],
        )

    def traces(x, y, w, h, z):
        path("FRONT", (x - w / 2, -38 + z), (x + w / 2, -38 + z))
        path("RIGHT", (142 + y - h / 2, -38 + z), (142 + y + h / 2, -38 + z))

    for x, y, d, z, label in [
        (20, 18, 10, 0, "Ø10 H7 通孔"),
        (20, 18, 18, 12, "Ø18±0.04 深4±0.03"),
        (95, 52, 10, 7, "Ø10 H7 深9±0.05"),
        (20, 60, 10, 10, "Ø10 H7 深6±0.05"),
    ]:
        entity("PLAN", "CIRCLE", (10, x), (20, y), (40, d / 2))
        leader(x + d / 2, y, label)
        traces(x, y, d, d, z)
    for y in (31, 43):
        path("CUT", (46, y), (72, y))
    arc("CUT", 46, 37, 6, 90, 270)
    arc("CUT", 72, 37, 6, 270, 90)
    leader(72, 43, "槽 38×12±0.03 深5±0.05")
    traces(59, 37, 38, 12, 11)
    rows.extend([(0, "ENDSEC"), (0, "EOF")])
    return "".join(f"{k}\n{v}\n" for k, v in rows).encode()


def near(p, q):
    return math.dist(p, q) <= 1e-6


def loops(unordered):
    """Orient closed components, refusing open and branching networks."""
    while unordered:
        first = unordered.pop()
        path = [first]
        while True:
            point = path[-1]["b"]
            choices = [
                (i, k)
                for i, e in enumerate(unordered)
                for k in ("a", "b")
                if near(e[k], point)
            ]
            if near(point, first["a"]):
                need(not choices, "轮廓相触或分叉")
                break
            need(len(choices) == 1, f"开口或分叉 · 第 {path[-1]['line']} 行")
            i, k = choices[0]
            e = unordered.pop(i)
            if k == "b":
                e = dict(e, a=e["b"], b=e["a"], sweep=-e["sweep"])
            path.append(e)
        yield path


def profile(path):
    """Exact extrema and signed Green integral, including concave circular segments."""
    points = []
    area = 0
    for e in path:
        a, b, t = e["a"], e["b"], e["sweep"]
        points.extend([a, b])
        area += a[0] * b[1] - a[1] * b[0]
        if t:
            r = e["r"]
            area += r * r * (t - math.sin(t))
            x, y = e["center"]
            start = math.atan2(a[1] - y, a[0] - x)
            for j in range(4):
                u = j * math.pi / 2
                if ((u - start) * (1 if t > 0 else -1)) % math.tau <= abs(t) + 1e-10:
                    points.append([x + r * math.cos(u), y + r * math.sin(u)])
    xs, ys = zip(*points)
    box = [min(xs), min(ys), max(xs), max(ys)]
    need(abs(area) > 0.01, "轮廓面积异常")
    return {"box": box, "area": abs(area) / 2, "edges": path}


def fit_limits(table, fit, d):
    need(type(table) == list and len(table) <= 200, "请提供已核准的本地偏差表")
    rows = []
    for row in table:
        need(
            type(row) == dict
            and set(row) == {"source", "fit", "above", "up_to", "lower_um", "upper_um"},
            "偏差表字段不完整",
        )
        if row["fit"] == fit and real(row["above"], 0) < d <= real(row["up_to"], 0):
            rows.append(row)
    need(len(rows) == 1, "配合带缺失或重叠，请提供唯一的已核准区间")
    r = rows[0]
    a, b = [real(r[k], -10000, 10000) / 1000 for k in ("lower_um", "upper_um")]
    need(-d / 2 < a < b < d / 2, "配合偏差范围无效")
    return {"fit": fit, "source": expect(r["source"]), "deviation": [a, b]}


def annotation(h, label, hdr, table):
    s = re.sub(r"\s+", "", label.replace("%%c", "Ø").replace("%%p", "±"))
    t = hdr["thickness"]
    m = re.fullmatch(r"(.+?)(?:通孔|THRU|(?:深|DEPTH)" + DEC + "±" + DEC + ")", s)
    need(m, "缺少通孔标记或深度公差")
    through = not m[2]
    depth = t if through else real(float(m[2]), 0.1, t - 0.1)
    tol = (
        hdr["thickness_tol"]
        if through
        else real(
            float(m[3]), 1e-6, min(depth, t - depth - hdr["thickness_tol"]) - 1e-6
        )
    )
    h.update(depth=depth, through=through, z=t - depth, depth_tol=tol)
    if "d" in h:
        n = re.fullmatch("[Ø⌀Φ]" + DEC + r"(?:(?:±" + DEC + r")|([A-Z]\d{1,2}))", m[1])
        need(n and abs(float(n[1]) - h["d"]) < 1e-6, "圆孔直径或公差与图形不符")
        if n[2]:
            u = real(float(n[2]), 1e-6, h["d"] * 0.49)
            h.update(fit="", source="drawing", deviation=[-u, u])
        else:
            h.update(fit_limits(table, n[3], h["d"]))
    else:
        n = re.fullmatch("(?:槽|POCKET)" + DEC + "[x×X]" + DEC + "±" + DEC, m[1])
        w, b = [h["box"][i + 2] - h["box"][i] for i in [0, 1]]
        need(
            n and near([float(n[1]), float(n[2])], [w, b]),
            "槽 XY 外廓尺寸或公差与图形不符",
        )
        h.update(w=w, h=b, tol=real(float(n[3]), 1e-6, min(w, b) * 0.49))


def decode(raw, table):
    hdr, lines, borders = {}, {}, {}
    edges = {"PROFILE": [], "CUT": []}
    projections = {"FRONT": [], "RIGHT": []}
    labels, leaders, holes = [], [], []
    for typ, line, c in split(raw):

        def one(k, default=None, c=c, line=line):
            seq = c.get(k, [default])
            need(
                len(seq) == 1 and seq[0] is not None, f"第 {line} 行字段 {k} 缺失或重复"
            )
            return seq[0]

        def num(v):
            return real(float(v), -1e5, 1e5)

        def point(k=10):
            return [num(one(k)), num(one(k + 10))]

        def points(c=c):
            need(2 <= len(c.get(10, [])) == len(c.get(20, [])) <= 64, "坐标列不完整")
            return [[num(x), num(y)] for x, y in zip(c[10], c[20])]

        layer = one(8)
        for k, u in [
            (30, 0),
            (31, 0),
            (38, 0),
            (39, 0),
            (210, 0),
            (220, 0),
            (230, 1),
            (67, 0),
        ]:
            need(
                all(num(v) == u for v in c.get(k, [])),
                "仅支持模型空间 XY，不能带厚度或翻转坐标",
            )
        if typ == "LWPOLYLINE":
            need(
                int(one(70)) & 1
                and all(num(v) == 0 for k in [40, 41, 42, 43] for v in c.get(k, [])),
                "请将带宽或凸度多段线分解为 LINE / ARC",
            )
            p = points()
            need(len(p) == int(one(90)), "多段线顶点数量不符")
        if layer in edges and typ in ("LINE", "ARC", "LWPOLYLINE"):
            if typ == "ARC":
                r = real(num(one(40)), 0.1, 10000)
                x, y = point()
                a, b = map(math.radians, [num(one(50)), num(one(51))])
                t = (b - a) % math.tau

                def at(v, x=x, y=y, r=r):
                    return [x + r * math.cos(v), y + r * math.sin(v)]

                edges[layer].append(
                    {
                        "line": line,
                        "a": at(a),
                        "b": at(b),
                        "sweep": t,
                        "center": [x, y],
                        "r": r,
                    }
                )
            else:
                if typ == "LINE":
                    p = [point(), point(11)]
                for a, b in zip(p, p[1:] + (p[:1] if typ != "LINE" else [])):
                    edges[layer].append({"line": line, "a": a, "b": b, "sweep": 0})
        elif layer == "PLAN" and typ == "CIRCLE":
            x, y = point()
            r = real(num(one(40)), 0.1, 10000)
            holes.append(
                {
                    "x": x,
                    "y": y,
                    "d": 2 * r,
                    "area": math.pi * r * r,
                    "box": [x - r, y - r, x + r, y + r],
                    "line": line,
                }
            )
        elif layer in projections and typ == "LWPOLYLINE":
            need(layer not in borders and len(p) == 4, "每个视图须有一个矩形基准框")
            xs, ys = zip(*p)
            need(
                len(set(xs)) == len(set(ys)) == 2
                and len(set(map(tuple, p))) == 4
                and all(a[0] == b[0] or a[1] == b[1] for a, b in zip(p, p[1:] + p[:1])),
                "矩形基准框有误",
            )
            borders[layer] = [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]
            lines[layer] = [line]
        elif layer in projections and typ == "LINE":
            a, b = sorted([point(), point(11)])
            need(
                abs(a[1] - b[1]) < 1e-6 and b[0] - a[0] > 0.1, "视图中仅接受水平孔底线"
            )
            projections[layer].append(([a[0], b[0], a[1]], line))
        elif layer == "NOTES" and typ == "LEADER":
            p = points()
            need(len(p) == int(one(76)), "引线端点数不符")
            leaders.append((p[0], p[-1], line))
        elif layer == "NOTES" and typ in ("TEXT", "MTEXT"):
            label = expect("".join(c.get(3, [])) + one(1), 300)
            for k, pattern in HEAD.items():
                m = re.fullmatch(
                    "(?:" + pattern + r")\s*[:：=]?\s*(.+)", label, re.IGNORECASE
                )
                if m:
                    need(k not in hdr, "标题重复")
                    hdr[k] = m[1]
                    lines[k] = [line]
                    break
            else:
                labels.append((point(), label, line))
        else:
            raise ValueError(f"第 {line} 行未识别 {layer} / {typ}")
    need(
        set(hdr) == set(HEAD)
        and all(re.fullmatch(r"[\w.()-]{1,60}", hdr[k]) for k in ("part", "revision")),
        "标题字段缺失或格式错误",
    )
    need(
        hdr["projection"].lower() in ("第三角法", "第三角", "third angle")
        and hdr["unit"].lower() in ("mm", "毫米")
        and hdr["scale"] == "1:1",
        "仅接受第三角、毫米及 1:1 视图",
    )
    m = re.fullmatch(DEC + r"\s*±\s*" + DEC, hdr["thickness"])
    need(m, "板厚缺少公差")
    t = real(float(m[1]), 0.2, 5000)
    hdr.update(thickness=t, thickness_tol=real(float(m[2]), 1e-6, t * 0.49))
    for path in edges.values():
        need(
            len(path) <= 256 and all(math.dist(e["a"], e["b"]) >= 0.01 for e in path),
            "轮廓过多或边端过近",
        )
    outer = list(loops(edges["PROFILE"]))
    need(len(outer) == 1, "仅接受一个闭合外轮廓")
    base = profile(outer[0])
    lines["profile"] = [e["line"] for e in base["edges"]]
    holes.extend(profile(loop) for loop in loops(edges["CUT"]))
    need(
        0 < len(holes) == len(leaders) == len(labels) <= 48,
        "特征、引线与尺寸必须一一对应",
    )
    for i, layer in enumerate(projections):
        need(layer in borders, "缺少投影基准框")
        _, _, w, h = borders[layer]
        need(
            near([w, h], [base["box"][i + 2] - base["box"][i], t]),
            "投影法、比例或板厚冲突",
        )

    def hit(p, h):
        if "d" in h:
            return abs(math.dist(p, [h["x"], h["y"]]) - h["d"] / 2) < 0.01
        return any(math.dist(p, e["a"]) < 0.01 for e in h["edges"])

    for j, h in enumerate(holes, 1):
        refs = [r for r in leaders if hit(r[0], h)]
        need(
            len(refs) == 1 and sum(hit(refs[0][0], obj) for obj in holes) == 1,
            "引线特征歧义",
        )
        ref = refs[0]
        texts = [r for r in labels if math.dist(ref[1], r[0]) < 0.01]
        need(
            len(texts) == 1
            and sum(math.dist(r[1], texts[0][0]) < 0.01 for r in leaders) == 1,
            "引线尺寸歧义",
        )
        annotation(h, texts[0][1], hdr, table)
        key = ("H" if "d" in h else "S") + f"{j:02}"
        h["id"] = key
        lines[key] = {
            "plan": [h["line"]] if "d" in h else [e["line"] for e in h["edges"]],
            "label": texts[0][2],
            "leader": ref[2],
        }
        for i, layer in enumerate(projections):
            x, y, _, _ = borders[layer]
            offset = x - base["box"][i]
            trace = [offset + h["box"][i], offset + h["box"][i + 2], y + h["z"]]
            matches = [a for a in projections[layer] if near(a[0], trace)]
            need(len(matches) == 1, f"{key} 在 {layer} 的位置、深度或宽度冲突或重叠")
            lines[key][layer] = matches[0][1]
    for layer, items in projections.items():
        need(
            len(items) == len({lines[h["id"]][layer] for h in holes}) == len(holes),
            "投影特征遗漏或重用",
        )
    return {
        "header": hdr,
        "profile": base,
        "features": holes,
        "registrations": borders,
    }, lines


def reference_record():
    """Frozen answer key for the synthetic FT-MV101, never computed by the extractor."""
    return {
        "header": {
            "part": "FT-MV101",
            "revision": "B",
            "projection": "第三角法",
            "scale": "1:1",
            "unit": "mm",
            "thickness": 16,
            "thickness_tol": 0.05,
        },
        "profile": [
            [48, 80, 72, 80, 60, 80, 12, 1],
            [72, 80, 110, 80],
            [110, 80, 120, 70, 110, 70, 10, -1],
            [120, 70, 120, 10],
            [120, 10, 110, 0, 110, 10, 10, -1],
            [110, 0, 10, 0],
            [10, 0, 0, 10, 10, 10, 10, -1],
            [0, 10, 0, 70],
            [0, 70, 10, 80, 10, 70, 10, -1],
            [10, 80, 48, 80],
        ],
        "cuts": {
            "S05": [
                [72, 31, 72, 43, 72, 37, 6, 1],
                [72, 43, 46, 43],
                [46, 43, 46, 31, 46, 37, 6, 1],
                [46, 31, 72, 31],
            ]
        },
        "dimensions": {
            "BODY.T": [16, 15.95, 16.05],
            "H01.X": [20, 19.95, 20.05],
            "H01.Y": [18, 17.95, 18.05],
            "H01.D": [10, 10, 10.015],
            "H02.X": [20, 19.95, 20.05],
            "H02.Y": [18, 17.95, 18.05],
            "H02.D": [18, 17.96, 18.04],
            "H02.DEPTH": [4, 3.97, 4.03],
            "H03.X": [95, 94.95, 95.05],
            "H03.Y": [52, 51.95, 52.05],
            "H03.D": [10, 10, 10.015],
            "H03.DEPTH": [9, 8.95, 9.05],
            "H04.X": [20, 19.95, 20.05],
            "H04.Y": [60, 59.95, 60.05],
            "H04.D": [10, 10, 10.015],
            "H04.DEPTH": [6, 5.95, 6.05],
            "S05.X": [59, 58.95, 59.05],
            "S05.Y": [37, 36.95, 37.05],
            "S05.W": [38, 37.97, 38.03],
            "S05.H": [12, 11.97, 12.03],
            "S05.DEPTH": [5, 4.95, 5.05],
        },
    }
