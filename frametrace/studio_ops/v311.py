import math

from .v300 import choice, cross, dot, dump, get, number, project, spec, sub, unit, val
from .v310 import ue

SPEC = spec(
    "三轴投影标定",
    "模拟 UE 坐标系成像并与 CAD 比较。故意镜像选项用于演练失败。单位为 1920 × 1080 像素。",
    number("length", "三轴长度 mm", 10, 0.1, 100),
    number("tol", "像素误差上限", 0.01, 0.000001, 5),
    choice("fault", "映射方式", "约定映射", "故意镜像"),
)


def run(ctx, d):
    length = val(d["length"], 0.1, 100)
    tol = val(d["tol"], 0.000001, 5)
    rows = []
    for f in get(ctx)["track"]:
        eye = ue(f["eye"], [0] * 3)
        forward = unit(sub(ue(f["at"], [0] * 3), eye))
        right = unit(cross([0, 0, 1], forward))
        up = cross(forward, right)
        residuals = []
        for k in range(3):
            pt = [x + (length if i == k else 0) for i, x in enumerate(f["at"])]
            expected = project(f, pt)
            ray = sub(ue(pt, [0] * 3), eye)
            scale = f["lens"] / 36 * 1920 / dot(forward, ray)
            sx = -1 if d["fault"] == "故意镜像" else 1
            actual = [960 + dot(right, ray) * sx * scale, 540 - dot(up, ray) * scale]
            residuals.append(
                math.dist(actual, [1920 * expected[0], 1080 * expected[1]])
            )
        rows.append(
            {
                "帧": f["frame"],
                "最大误差 px": max(residuals),
                "通过": max(residuals) <= tol,
            }
        )
    bad = sum(not row["通过"] for row in rows)
    dump(ctx.out, "projection.json", rows)
    return dict(
        summary=f"数学投影复核 · {bad} 帧超差",
        rows=rows,
        data=dict(bad=bad, ue_verified=False),
        warnings=["禁止以此映射交接"] if bad else ["仍需 UE 实测"],
    )
