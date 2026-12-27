from ..production import *

from .n017 import previous

SPEC = spec(
    "装配驱动与双视图",
    "局部偏移先由父轴变换，再施加关节驱动。平面与正视图采用同一比例。爆炸偏移为展示值。",
    num("frames", "含起点的总帧数", 25, 2, 121, step=1),
    num("fps", "帧率", 24, 1, 120, step=1),
    num("explode", "沿局部偏移展开 %", 0, 0, 300),
    toggle("isolate", "只显示跟踪件"),
)


def add(a, b):
    return [x + y for x, y in zip(a, b)]


def cross(a, b):
    return [
        a[(j + 1) % 3] * b[(j + 2) % 3] - b[(j + 1) % 3] * a[(j + 2) % 3]
        for j in range(3)
    ]


def mul(a, b):
    return [a[j] * b[3] + b[j] * a[3] + v for j, v in enumerate(cross(a, b))] + [
        a[3] * b[3] - sum(a[j] * b[j] for j in range(3))
    ]


def rotate(q, p):
    return mul(mul(q, p + [0]), [-q[0], -q[1], -q[2], q[3]])[:3]


def pose(items, t, explode=0):
    poses = {}
    for a in items:
        parent = poses.get(a["parent"], dict(xyz=[0, 0, 0], q=[0, 0, 0, 1]))
        v = t * a["drive"]
        j = "xyz".index(a["axis"])
        p = [x * (1 + t * explode / 100) for x in a["offset"]]
        theta = math.radians(v) / 2 if a["joint"] == "hinge" else 0
        q = [0, 0, 0, math.cos(theta)]
        q[j] = math.sin(theta)
        if a["joint"] == "slider":
            p[j] += v
        poses[a["id"]] = dict(
            xyz=add(parent["xyz"], rotate(parent["q"], p)),
            q=mul(parent["q"], q),
            drive=v,
        )
    return poses


def run(ctx, d):
    a = previous(ctx, "n037")
    n = d["frames"]
    need(type(n) == int and 2 <= n <= 121, "帧数错误")
    frames = [pose(a["items"], i / (n - 1), d["explode"]) for i in range(n)]
    out = dict(
        assembly=a["id"],
        frames=frames,
        fps=d["fps"],
        explode=d["explode"],
        focus=a["focus"],
    )
    out["id"] = fingerprint(out)
    dump(ctx, "poses.json", out)
    r = max(
        abs(v) + x["radius"]
        for x in a["items"]
        for f in frames
        for v in f[x["id"]]["xyz"]
    )
    s = '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="480"><rect width="100%" height="100%" fill="#101821"/>'
    for view, j in enumerate((1, 2)):
        s += f'<text x="{20 + 480 * view}" y="25" fill="#bcd">{["XY", "XZ"][view]} · mm</text>'
        for x in sorted(a["items"], key=lambda x: x["id"] == a["focus"]):
            key = x["id"]
            focus = key == a["focus"]
            if d["isolate"] and not focus:
                continue
            pts = [
                (
                    240 + 480 * view + 210 * f[key]["xyz"][0] / r,
                    240 - 210 * f[key]["xyz"][j] / r,
                )
                for f in frames
            ]
            color = "#ffc166" if focus else "#8da2b6"
            path = " ".join(f"{a},{b}" for a, b in pts)
            u, v = pts[-1]
            q = rotate(frames[-1][key]["q"], [1, 0, 0])
            s += f'<polyline points="{path}" fill="none" stroke="{color}"/><circle cx="{u}" cy="{v}" r="{210 * x["radius"] / r}" fill="{color}" opacity=".6"/><path d="M{u},{v}l{q[0] * 32},{-q[j] * 32}" stroke="white"/><text x="{u}" y="{v - 12}" fill="white">{key}</text>'
    (ctx.out / "views.svg").write_text(s + "</svg>")
    return result(
        f"{n} 帧 · 跟踪 {a['focus']}",
        [
            dict(实例=i, 驱动=p["drive"], 终点=str([round(v, 4) for v in p["xyz"]]))
            for i, p in frames[-1].items()
        ],
        **out,
    )
