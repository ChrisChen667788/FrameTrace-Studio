from .v200 import form, need, dump
from itertools import combinations
from .. import cad
from .v204 import boolean, volume
from .v209 import assembly_field, resolve

SPEC = form(
    "实体干涉复核",
    "先以外接盒筛选，再对重叠候选求实际相交体积。相切不计穿入，不判断运动与安装余量。",
    assembly_field(),
)


def solid(p):
    from ..cad_kernel import _cyl, gp_Pnt, BRepPrimAPI_MakeBox

    a, b, c = p["size"]
    x, y, z = p["pos"]
    z -= c / 2
    if p["kind"] == "box":
        return BRepPrimAPI_MakeBox(gp_Pnt(x - a / 2, y - b / 2, z), a, b, c).Shape()
    body = _cyl(x, y, z, a / 2, c)
    return (
        boolean(body, _cyl(x, y, z - 1, p["inner"] / 2, c + 2)) if p["inner"] else body
    )


def check(items):
    need(len(items) > 1, "至少两个零件才能检查")
    rows = []
    pairs = []
    shapes = {}
    for a, b in combinations(items, 2):
        depth = [
            (m + n) / 2 - abs(x - y)
            for m, n, x, y in zip(a["size"], b["size"], a["pos"], b["pos"])
        ]
        v = 0
        if min(depth) > 0:
            for p in [a, b]:
                if p["id"] not in shapes:
                    shapes[p["id"]] = solid(p)
            v = abs(volume(boolean(shapes[a["id"]], shapes[b["id"]], "common")))
        hit = v > 1e-7
        if hit:
            pairs.append([a["id"], b["id"]])
        rows.append(
            {
                "实例 A": a["id"],
                "实例 B": b["id"],
                "判定": "穿入" if hit else "未检出穿入",
                "相交 mm³": round(v, 8),
            }
        )
    rows.sort(key=lambda row: -row["相交 mm³"])
    return rows, pairs


def run(ctx, d):
    items = resolve(d["parts"])
    with cad._LOCK:
        rows, pairs = check(items)
    dump(ctx, "interference.json", dict(rows=rows, assembly=d["parts"]))
    return dict(
        summary=f"{len(rows)} 对静态检测 · {len(pairs)} 对穿入",
        rows=rows[:200],
        data=dict(pairs=pairs),
        warnings=["静态标称实体检查，判定阈值 10⁻⁷ mm³。完整对表见文件。"],
    )
