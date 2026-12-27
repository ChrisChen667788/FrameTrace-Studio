from .v200 import form, field, number, nums, need, dump
import math
from .. import cad
from .v204 import deliver, boolean

SPEC = form(
    "盲孔座板建模",
    "顶面向下钻削，Z 底面为 0，XY 原点在板心。depth 为 null 时贯穿。",
    number("w", "宽 mm", 120),
    number("h", "高 mm", 78),
    number("t", "板厚 mm", 12),
    field(
        "holes",
        "孔位 x、y、直径 d、平台深度 depth · mm",
        "json",
        [dict(x=-32, y=0, d=16, depth=8), dict(x=32, y=0, d=10, depth=None)],
    ),
)


def run(ctx, d):
    from ..cad_kernel import _cyl, BRepPrimAPI_MakeBox, gp_Pnt

    w, h, t = (nums(d[k]) for k in ("w", "h", "t"))
    holes = d["holes"]
    need(type(holes) == list and 1 <= len(holes) <= 32, "需要 1 至 32 个孔")
    seen = []
    vol = w * h * t
    rows = []
    with cad._LOCK:
        shape = BRepPrimAPI_MakeBox(gp_Pnt(-w / 2, -h / 2, 0), w, h, t).Shape()
        for i, a in enumerate(holes, 1):
            need(type(a) == dict and set(a) == {"x", "y", "d", "depth"})
            x, y = nums(a["x"], -w / 2, w / 2), nums(a["y"], -h / 2, h / 2)
            r = nums(a["d"]) / 2
            need(min(w / 2 - abs(x), h / 2 - abs(y)) - r >= 0.1, f"{i} 号孔超出边缘")
            need(
                all(math.hypot(x - X, y - Y) - r - R >= 0.1 for X, Y, R in seen),
                f"{i} 号孔与其他孔距离不足",
            )
            seen.append((x, y, r))
            through = a["depth"] is None
            z = t if through else nums(a["depth"], 0.1, t - 0.1)
            shape = boolean(shape, _cyl(x, y, -1 if through else t - z, r, z + 2))
            vol -= math.pi * r * r * z
            rows.append(
                {
                    "孔号": i,
                    "类型": "通孔" if through else "平底盲孔",
                    "直径 mm": r * 2,
                    "孔底 Z": round(t - z, 6),
                }
            )
        report = deliver(ctx, shape, vol, "mount")
        dump(ctx, "features.json", holes)
    return dict(
        summary=f"座板已回读 · {len(holes)} 孔 · 体积 {vol:.3f} mm³",
        rows=rows,
        data=report,
    )
