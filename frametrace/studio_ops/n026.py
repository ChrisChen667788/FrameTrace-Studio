from ..production import *
from .n017 import slug

SPEC = spec(
    "端口、流向与同件检查",
    "核对镜头中的流向箭头、零件身份、出入口和禁穿区域。坐标单位为 mm，适用于二维剖面直线段。",
    grid(
        "ports",
        "端口",
        [
            dict(id="inlet", kind="out", medium="水", point=[0, 0]),
            dict(id="outlet", kind="in", medium="水", point=[100, 0]),
        ],
    ),
    grid(
        "routes",
        "镜头、对象、起止端口、箭头方向",
        [
            dict(
                shot="S03",
                id="line1",
                part="tube",
                start="inlet",
                end="outlet",
                vector=[1, 0],
            )
        ],
    ),
    grid("walls", "禁止穿过的矩形区域", [dict(id="wall", bounds=[20, 5, 80, 8])]),
)


def xy(p):
    need(len(seq(p, 2)) == 2, "需要两个坐标")
    return [real(v) for v in p]


def inside(a, b, r):
    lo, hi = 0, 1
    for i in (0, 1):
        x, y = a[i], b[i]
        left, right = r[i], r[i + 2]
        if x == y:
            if not left <= x <= right:
                return False
        else:
            l, h = sorted([(v - x) / (y - x) for v in (left, right)])
            lo = max(lo, l)
            hi = min(hi, h)
    return lo <= hi


def run(ctx, d):
    ports = {}
    axes = {}
    physical = {}
    parts = {}
    seen = set()
    rows = []
    for item in seq(d["ports"]):
        k = slug(item["id"])
        need(k not in ports and item["kind"] in ("in", "out"), "端口编号或方向错误")
        if "axis" in item:
            axes[k] = xy(item["axis"])
        ports[k] = (xy(item["point"]), item["kind"], slug(item["medium"]))
    walls = []
    need(isinstance(d["walls"], list) and len(d["walls"]) <= 100, "禁入区域数量超限")
    for w in d["walls"]:
        a = [real(v) for v in seq(w["bounds"], 4)]
        need(len(a) == 4 and a[2] > a[0] and a[3] > a[1], "区域需正宽高")
        walls.append((slug(w["id"]), a))
    for route in seq(d["routes"]):
        s, k, p = [slug(route[t]) for t in ("shot", "id", "part")]
        need(
            (s, k) not in seen and parts.setdefault(k, p) == p,
            f"{s} · {k} 重复或替换了部件",
        )
        seen.add((s, k))
        need(route["start"] in ports and route["end"] in ports, "缺少端口")
        (a, m, u), (b, n, v) = ports[route["start"]], ports[route["end"]]
        dx, dy = xy(route["vector"])
        x, y = b[0] - a[0], b[1] - a[1]
        need(
            m == "out"
            and n == "in"
            and u == v
            and dx * x + dy * y > 0
            and abs(dx * y - dy * x) < 1e-6,
            f"{s} · {k} 流向或介质不一致",
        )
        if "serial" in route:
            need(
                physical.setdefault(p, slug(route["serial"])) == route["serial"],
                "同一部件实例序号变化",
            )
        for name, sign in [("start", 1), ("end", -1)]:
            if route[name] in axes:
                ax, ay = axes[route[name]]
                need(
                    abs(ax * y - ay * x) < 1e-6 and sign * (ax * x + ay * y) > 0,
                    "流向偏离端口外法线",
                )
        for name, r in walls:
            need(not inside(a, b, r), f"{s} · {k} 穿过 {name}")
        rows.append(dict(镜号=s, 部件=p, 介质=u, 长度=round(math.dist(a, b), 4)))
    dump(ctx, "flow-map.json", dict(data=d, rows=rows))
    return result(
        f"{len(rows)} 段流向一致",
        rows,
        ["仅校验所列直线段和禁入矩形。"],
        parts=parts,
        signature=fingerprint(d),
    )
