from .v200 import form, field, need, dump
from .v209 import assembly_field, resolve, vector
import math

SPEC = form(
    "直线全程扫查",
    "按归一化时间 t=0 至 1 匀速平移一个末端箱体。固定其余箱体，以三轴重叠区间求交，端面相触不计穿入。",
    assembly_field(),
    field("move", "移动实例", "text", "SLIDE"),
    field("delta", "总位移 [X,Y,Z] mm", "json", [145, 0, 0]),
)


def sweep(a, b, delta):
    lo, hi = 0.0, 1.0
    for x, y, m, n, v in zip(a["pos"], b["pos"], a["size"], b["size"], delta):
        r = (m + n) / 2
        if v == 0:
            if abs(y - x) >= r:
                return None
            continue
        t1, t2 = sorted([(y - x - r) / v, (y - x + r) / v])
        lo = max(lo, t1)
        hi = min(hi, t2)
        if hi <= lo:
            return None
    return lo, hi


def run(ctx, d):
    parts = resolve(d["parts"])
    delta = vector(d["delta"])
    length = math.hypot(*delta)
    need(
        length > 0.00001 and all(s["kind"] == "box" for s in parts) and len(parts) > 1,
        "需要非零位移且全部零件为箱体",
    )
    motion = next((s for s in parts if s["id"] == d["move"]), None)
    need(
        motion and not any(s.get("parent") == d["move"] for s in d["parts"]),
        "请选择不带子件的移动箱体",
    )
    rows = []
    for p in parts:
        if p is motion:
            continue
        hit = sweep(motion, p, delta)
        if hit:
            a, b = hit
            rows.append(
                {
                    "相交对象": p["id"],
                    "开始 t": a,
                    "结束 t": b,
                    "起始里程 mm": round(a * length, 6),
                    "终止里程 mm": round(b * length, 6),
                }
            )
    rows.sort(key=lambda r: r["开始 t"])
    data = dict(move=d["move"], delta=delta, hits=rows)
    dump(ctx, "stroke.json", data)
    return dict(
        summary=f"行程 {length:g} mm · {len(rows)} 个穿入区间",
        rows=rows,
        data=data,
        warnings=["边界为时间区间端点，仅适用无旋转的轴对齐刚性箱体。"],
    )
