import csv
import math

from .v300 import dump, get, number, spec, sub, val, vec
from .v309 import check

SPEC = spec(
    "虚幻机位交接",
    "仅生成数学转换清单。UE 约定 +X 前、+Y 右、+Z 上，原模型 X 右、Y 上、Z 朝观众。需在 UE 导入端绑定相机并复验。",
    dict(key="shift", type="json", label="UE 场景原点偏移 cm", default=[0, 0, 0]),
    number("start", "起始帧", 1001, 0, 100000, True),
)


def ue(p, shift):
    return [a + b / 10 for a, b in zip(shift, [-p[2], p[0], p[1]])]


def run(ctx, d):
    shift = vec(d["shift"])
    start = val(d["start"], 0, 100000, True)
    rows = []
    for f in check(get(ctx)):
        eye, at = ue(f["eye"], shift), ue(f["at"], shift)
        x, y, z = sub(at, eye)
        rows.append(
            dict(
                zip(
                    "frame x_cm y_cm z_cm target_x target_y target_z yaw_deg pitch_deg roll_deg lens_mm".split(),
                    [
                        start + f["frame"],
                        *eye,
                        *at,
                        math.degrees(math.atan2(y, x)),
                        math.degrees(math.atan2(z, math.hypot(x, y))),
                        0,
                        f["lens"],
                    ],
                )
            )
        )
    with (ctx.out / "camera_ue.csv").open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    data = dict(
        offset=shift,
        map="UE cm=(-Z,X,Y)/10 + offset",
        fps=24,
        sensor_width_mm=36,
        frame_start=start,
        ue_verified=False,
    )
    dump(ctx.out, "axes.json", data)
    return dict(
        summary=f"{len(rows)} 帧厘米制机位已导出",
        rows=rows,
        data=data,
        warnings=["未联调 UE，CSV 需要对应导入适配器"],
    )
