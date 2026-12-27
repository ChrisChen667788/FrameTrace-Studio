from .v200 import form, field, number, nums, need, dump
import math
from .v214 import parameters, settings

SPEC = form(
    "指针反读校准",
    "在 800 × 800 局部坐标中输入独立量测的指尖点，中心为 (400,400)。反读显示的是几何指示值。",
    *parameters(True),
    field(
        "tip", "测得端点 [X,Y]", "json", [400, 125], from_op="v214", from_key="data.tip"
    ),
    number("tol", "读数容差", 0.05, 0, 1000),
)


def run(ctx, d):
    data, _ = settings(d)
    need(type(d["tip"]) == list and len(d["tip"]) == 2, "请填写两个坐标")
    x, y = [nums(v, 0, 800) - 400 for v in d["tip"]]
    radius = math.hypot(x, y)
    need(245 <= radius <= 310, "端点不在读数环内")
    angle = (math.degrees(math.atan2(y, x)) - 135) % 360
    if angle >= 360 - 1e-5:
        angle = 0
    need(angle <= 270 + 1e-5, "指针落入刻度禁区")
    val = data["low"] + min(270, angle) / 270 * (data["high"] - data["low"])
    error = abs(val - data["value"])
    ok = error <= nums(d["tol"], 0, 1000) + 1e-9
    details = dict(
        expected=data["value"], actual=val, unit=d["unit"], delta=error, accepted=ok
    )
    dump(ctx, "reading.json", details)
    return dict(
        summary=f"反读 {val:.6g} {d['unit']} · " + ("容差内" if ok else "超差"),
        rows=[
            {
                "预期": data["value"],
                "实际": round(val, 7),
                "误差": round(error, 7),
                "容差": d["tol"],
            }
        ],
        data=details,
        warnings=["自动带入的坐标只用于自检，独立审样请覆盖为实测点。"],
    )
