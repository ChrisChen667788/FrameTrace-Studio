import itertools
import math

from .v300 import dump, features, get, number, project, spec, val

SPEC = spec(
    "视锥安全区复核",
    "对几何包围轮廓逐帧采样。圆形每面取 120 点；不含粒子与二次合成。",
    number("margin", "四边安全区 %", 4, 0, 30),
    number("lower", "底部额外保留 %", 2, 0, 30),
)


def outline(p):
    a, b, *_ = features(p)
    if p["kind"] in ("sleeve", "flange"):
        xy = [
            (a / 2 * math.cos(i * math.pi / 60), a / 2 * math.sin(i * math.pi / 60))
            for i in range(120)
        ]
    else:
        xy = itertools.product([-a / 2, a / 2], [-b / 2, b / 2])
    return [[x, y, z] for x, y in xy for z in [-p["thickness"] / 2, p["thickness"] / 2]]


def run(ctx, d):
    m = val(d["margin"], 0, 30) / 100
    lower = val(d["lower"], 0, 30) / 100
    pts = outline(ctx.project.params)
    rows = []
    bad = []
    for f in get(ctx)["track"]:
        x, y = zip(*(project(f, p) for p in pts))
        zone = [min(x), min(y), 1 - max(x), 1 - max(y)]
        clear = min(*zone[:3], zone[3] - lower) >= m
        if not clear:
            bad.append(f["frame"])
        rows.append(
            {
                "帧": f["frame"],
                "结果": "通过" if clear else "侵入",
                **{
                    k: round(v * 100, 3)
                    for k, v in zip(["左 %", "上 %", "右 %", "下 %"], zone)
                },
            }
        )
    dump(ctx.out, "frustum.json", rows)
    return dict(
        summary=f"{len(bad)} 帧侵入保留区",
        rows=rows,
        data=dict(bad=bad),
        warnings=["请后退或减少焦距"] if bad else [],
    )
