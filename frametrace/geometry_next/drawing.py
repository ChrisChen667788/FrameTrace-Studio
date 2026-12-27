"""Conservative 1:1 ASCII DXF importer. All lengths in mm."""

import math, re
from ..production import need, expect, real

P = [[0, 0], [105, 0], [105, 36], [83, 36], [76, 65], [21, 65], [0, 48]]
FEATURES = [(14, 16, 10, 0), (80, 16, 10, 4), (42, 46, 14, 6)]


def demo():
    line = [
        "0",
        "SECTION",
        "2",
        "HEADER",
        "9",
        "$INSUNITS",
        "70",
        "4",
        "0",
        "ENDSEC",
        "0",
        "SECTION",
        "2",
        "ENTITIES",
    ]

    def add(kind, *pairs):
        line.extend(["0", kind, "8", "0"])
        for key, value in pairs:
            line.extend([str(key), str(value)])

    add(
        "LWPOLYLINE",
        (90, len(P)),
        (70, 1),
        *(i for x, y in P for i in [(10, x), (20, y)]),
    )
    for j, label in enumerate(
        [
            "图号：FL-105",
            "修订 B",
            "投影法 第一角法",
            "比例 1:1",
            "单位 mm",
            "厚度 12±0.05",
        ]
    ):
        add("TEXT", (10, 130), (20, 25 + 8 * j), (40, 3), (1, label))
    for x, y, d, z in FEATURES:
        add("CIRCLE", (10, x), (20, y), (40, d / 2))
        add(
            "LEADER",
            (76, 3),
            (10, x + d / 2),
            (20, y),
            (10, x + 10),
            (20, y + 9),
            (10, x + 14),
            (20, y + 9),
        )
        add(
            "TEXT",
            (10, x + 14),
            (20, y + 9),
            (40, 2),
            (1, f"Ø{d} H7 ±0.02 " + (f"深{z}±0.1" if z else "通孔")),
        )
    return ("\n".join(line + ["0", "ENDSEC", "0", "EOF"]) + "\n").encode()


def split(raw):
    need(len(raw) < 2_000_000 and b"\x00" not in raw, "限 2 MB 文本 DXF")
    try:
        lines = raw.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        lines = raw.decode("gb18030").splitlines()
    need(len(lines) % 2 == 0 and len(lines) < 100000, "DXF 分组损坏或过大")
    pairs = [(int(k), v.strip()) for k, v in zip(lines[::2], lines[1::2])]
    need(pairs[-1:] == [(0, "EOF")], "缺少 EOF")
    units = [pairs[j + 1] for j, p in enumerate(pairs[:-1]) if p == (9, "$INSUNITS")]
    need(units == [(70, "4")], "需显式 $INSUNITS=4 mm")
    active = False
    rows = []
    for i, (k, v) in enumerate(pairs):
        if (k, v) == (0, "ENDSEC"):
            active = False
        if (k, v) == (2, "ENTITIES"):
            active = True
            continue
        if not active:
            continue
        if k == 0:
            rows.append((v, i * 2 + 1, {}))
        else:
            need(rows, "实体顺序错误")
            rows[-1][2].setdefault(k, []).append(v)
    need(1 <= len(rows) <= 1000, "实体数 1–1000")
    return rows


def chain(edges):
    path = list(edges.pop())
    while edges:
        choices = [
            (i, e[1 - j])
            for i, e in enumerate(edges)
            for j, p in enumerate(e)
            if p == path[-1]
        ]
        need(len(choices) == 1, "轮廓分叉、多环或开口")
        i, p = choices[0]
        edges.pop(i)
        path.append(p)
    need(path[0] == path[-1], "线段未闭合")
    return path[:-1]


def dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
    return math.dist(p, (a[0] + dx * t, a[1] + dy * t))


def validate(p, holes):
    need(
        3 <= len(p) <= 200 and len(set(map(tuple, p))) == len(p),
        "轮廓顶点 3–200 且唯一",
    )
    edges = list(zip(p, p[1:] + p[:1]))

    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    for i, (a, b) in enumerate(edges):
        need(math.dist(a, b) >= 0.1, "边长不足 0.1 mm")
        for c, d in edges[i + 1 :]:
            if a in (c, d) or b in (c, d):
                continue
            need(
                cross(a, b, c) * cross(a, b, d) > 0
                or cross(c, d, a) * cross(c, d, b) > 0,
                "相交或共线歧义",
            )
    for j, h in enumerate(holes):
        x, y, r = h["x"], h["y"], h["d"] / 2
        inside = (
            sum(
                1
                for a, b in edges
                if (a[1] > y) != (b[1] > y)
                and (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0] > x
            )
            % 2
        )
        need(
            inside and min(dist((x, y), a, b) for a, b in edges) >= r + 0.1,
            "孔越界或距外缘不足 0.1 mm",
        )
        need(
            all(
                math.dist((x, y), (g["x"], g["y"])) >= r + g["d"] / 2 + 0.1
                for g in holes[:j]
            ),
            "孔重叠或间距不足 0.1 mm",
        )
    return abs(sum(a[0] * b[1] - a[1] * b[0] for a, b in edges)) / 2


HEAD = {
    "part": "图号|零件号|PART(?: NO\\.?)?|DRAWING NO\\.?",
    "revision": "修订(?:号)?|版本|REV(?:ISION)?\\.?",
    "projection": "投影法?|PROJECTION",
    "scale": "比例|SCALE",
    "unit": "单位|UNITS?",
    "thickness": "厚度|板厚|THK|THICKNESS",
}
DEC = r"(\d+(?:\.\d+)?)"


def decode(raw):
    hdr = {}
    lines = {}
    leader = []
    labels = []
    circles = []
    outline = []
    edges = []
    for typ, line, c in split(raw):

        def number(v):
            return real(float(v), -1e5, 1e5)

        def points(k=10):
            need(
                k in c and k + 10 in c and len(c[k]) == len(c[k + 10]), "坐标数量不匹配"
            )
            return [[number(x), number(y)] for x, y in zip(c[k], c[k + 10])]

        if typ not in ("TEXT", "MTEXT"):
            for k, default in (
                (30, 0),
                (31, 0),
                (38, 0),
                (39, 0),
                (42, 0),
                (210, 0),
                (220, 0),
                (230, 1),
            ):
                if typ == "LEADER" and k == 42:
                    continue
                need(
                    all(number(v) == default for v in c.get(k, [])),
                    "禁止非 XY、曲线段或非零凸度",
                )
        if typ == "LWPOLYLINE":
            need(
                not outline and int(c.get(70, ["0"])[0]) & 1,
                "只支持一条外轮廓且必须闭合",
            )
            outline = points()
            need(int(c[90][0]) == len(outline), "顶点数量错误")
            lines["outline"] = [line]
        elif typ == "LINE":
            edges.append([points()[0], points(11)[0]])
            lines.setdefault("outline", []).append(line)
        elif typ == "CIRCLE":
            circles.append((points()[0], real(number(c[40][0]), 0.1, 1e4), line))
        elif typ == "LEADER":
            p = points()
            need(len(p) > 1, "引线不完整")
            leader.append((p, line))
        elif typ in ("TEXT", "MTEXT"):
            value = (
                expect("".join(c.get(3, []) + c.get(1, [])), 300)
                .replace("%%c", "Ø")
                .replace("%%p", "±")
            )
            for k, pattern in HEAD.items():
                m = re.fullmatch("(?:" + pattern + r")\s*[:：=]?\s*(.+)", value, re.I)
                if m:
                    need(k not in hdr, "重复或冲突标题 " + k)
                    hdr[k] = m[1]
                    lines[k] = [line]
                    break
            else:
                labels.append((points()[0], value, line))
        else:
            raise ValueError(f"暂不支持 {typ} 第 {line} 行，不能忽略")
    need(not (outline and edges), "外轮廓存在多种定义")
    p = chain(edges) if edges else outline
    need(set(hdr) == set(HEAD), "标题栏缺项 " + ",".join(set(HEAD) - set(hdr)))
    need(
        all(re.fullmatch(r"[\w.()-]{1,60}", hdr[k]) for k in ("part", "revision")),
        "图号或修订格式错误",
    )
    need(
        hdr["projection"].lower()
        in ("第一角", "第三角", "第一角法", "第三角法", "first angle", "third angle")
        and hdr["scale"] == "1:1"
        and hdr["unit"].lower() in ("mm", "毫米"),
        "投影、单位或比例不确定",
    )
    m = re.fullmatch(DEC + r"\s*±\s*" + DEC, hdr["thickness"])
    need(m, "板厚需公差")
    t = real(float(m[1]), 0.2, 5000)
    hdr.update(thickness=t, thickness_tol=real(float(m[2]), 1e-6, t * 0.49))
    lines["thickness_tol"] = lines["thickness"]
    need(
        len(leader) == len(labels) == len(circles) <= 64,
        "引线、标注与孔须逐一对应，未知标注不可省略",
    )
    holes = []
    for g, line in leader:
        matches = [
            c
            for c in circles
            if min(math.dist(c[0], g[0]), abs(math.dist(c[0], g[0]) - c[1])) <= 0.01
        ]
        texts = [l for l in labels if math.dist(l[0], g[-1]) <= 2]
        need(len(matches) == len(texts) == 1, "引线无法唯一定位")
        c = matches[0]
        l = texts[0]
        circles.remove(c)
        labels.remove(l)
        m = re.fullmatch(
            r"[ØΦ⌀]"
            + DEC
            + r"([A-Z]\d{1,2})?±"
            + DEC
            + r"(?:(?:通孔|THRU)|(?:深|DEPTH)"
            + DEC
            + "±"
            + DEC
            + ")",
            re.sub(r"\s", "", l[1]),
            re.I,
        )
        need(m, "孔径、深度、公差缺失或不支持 " + l[1])
        dia = real(float(m[1]), 0.2, 2e4)
        need(abs(dia - c[1] * 2) < 1e-6, "孔标注与图形不符")
        depth = real(float(m[4]), 0.1, t - 0.1) if m[4] else t
        h = dict(
            id=f"H{len(holes) + 1:02}",
            x=c[0][0],
            y=c[0][1],
            d=dia,
            depth=depth,
            z=t - depth,
            internal=True,
            fit=m[2] or "",
            d_tol=real(float(m[3]), 1e-6, 0.49 * dia),
            depth_tol=real(float(m[5]), 1e-6, min(0.49 * depth, t - depth))
            if m[5]
            else hdr["thickness_tol"],
        )
        holes.append(h)
        lines[h["id"]] = [line, c[2], l[2]]
    validate(p, holes)
    return dict(header=hdr, outline=p, features=holes), lines
