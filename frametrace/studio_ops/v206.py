from .v200 import form, number, nums, need
from .. import cad
import math
from .v204 import deliver, boolean

SPEC = form(
    "异形密封垫片",
    "按当前圆法兰分度圆派生开缺口的密封垫。仅为标称形状，未评估密封性能。",
    number("rim", "外径单侧缩进 mm", 1, 0),
    number("clear", "孔径增加 mm", 1, 0),
    number("t", "垫片厚度 mm", 2),
    number("slot", "顶部定位圆弧缺口半径 mm", 3, 0, 100),
)


def run(ctx, d):
    from ..cad_kernel import _cyl

    p = cad.validate(ctx.project.params)
    need(p["kind"] == "flange", "请选择连接法兰工程")
    w, _, b, xy = cad.features(p)
    r = w / 2 - nums(d["rim"], 0)
    h = (p["hole_diameter"] + nums(d["clear"], 0)) / 2
    t = nums(d["t"])
    s = nums(d["slot"], 0, 100)
    inner = b + nums(d["clear"], 0) / 2
    need(
        min(r, inner) >= 0.1
        and p["pitch_diameter"] / 2 - inner - h >= 0.1
        and r - p["pitch_diameter"] / 2 - h >= 0.1,
        "安装孔与密封边发生干涉",
    )
    need(2 * h + 0.1 <= math.dist(*xy[:2]), "安装孔相交")
    need(
        r - s - inner >= 0.1 and all(math.dist(pt, (0, r)) > h + s + 0.1 for pt in xy),
        "定位缺口碰到安装孔或中心孔",
    )
    with cad._LOCK:
        body = _cyl(0, 0, 0, r, t)
        for (x, y), dia in [((0, 0), inner)] + [(pt, h) for pt in xy]:
            body = boolean(body, _cyl(x, y, -1, dia, t + 2))
        area = math.pi * (r * r - inner * inner - len(xy) * h * h)
        if s:
            body = boolean(body, _cyl(0, r, -1, s, t + 2))
            area -= (
                s * s * math.acos(s / (2 * r))
                + 2 * r * r * math.asin(s / (2 * r))
                - 0.5 * s * math.sqrt(4 * r * r - s * s)
            )
        rep = deliver(ctx, body, area * t, "gasket")
    return dict(
        summary=f"垫片 · 外径 {2 * r:g} mm · {len(xy)} 个安装孔",
        data=rep,
        rows=[
            {"孔号": i, "X": round(x, 5), "Y": round(y, 5), "孔径 mm": 2 * h}
            for i, (x, y) in enumerate(xy, 1)
        ],
    )
