import json
import math

from PIL import Image, ImageDraw

from .v300 import dot, dump, file, get, number, spec, sub, unit, val, vec

SPEC = spec(
    "运镜速度与停顿",
    "默认读取本版轨道，可导入镜证 rail.json。连续完全静止会提示人工区分定格与缺帧。",
    file("rail", "轨道（可选）", ".json", False),
    number("limit", "角速度上限 °/秒", 60, 1, 360),
    number("hold", "允许停顿帧数", 3, 0, 100, True),
)


def check(data):
    t = data.get("track") if isinstance(data, dict) else None
    if (
        not isinstance(t, list)
        or not 2 <= len(t) <= 288
        or data.get("fps") != 24
        or data.get("unit") != "mm"
    ):
        raise ValueError("请输入毫米制 24 fps 轨道")
    for i, f in enumerate(t):
        if not isinstance(f, dict) or f.get("frame") != i:
            raise ValueError("轨道帧号不连续")
        vec(f.get("eye"))
        vec(f.get("at"))
        unit(sub(f["eye"], f["at"]))
        val(f.get("lens"), 16, 160)
    return t


def run(ctx, d):
    frames = check(json.loads(d["rail"]) if d["rail"] else get(ctx))
    limit = val(d["limit"], 1, 360)
    hold = val(d["hold"], 0, 100, True)
    rows = []
    values = []
    still = 0
    bad = 0

    def ray(f):
        return unit(sub(f["eye"], f["at"]))

    for a, b in zip(frames, frames[1:]):
        speed = math.dist(a["eye"], b["eye"]) * 24
        angle = math.degrees(math.acos(min(1, max(-1, dot(ray(a), ray(b)))))) * 24
        still = (
            still + 1
            if a["eye"] == b["eye"] and a["at"] == b["at"] and a["lens"] == b["lens"]
            else 0
        )
        alarm = "停滞" if still > hold else "超速" if angle > limit else ""
        bad += int(bool(alarm))
        values.append(angle)
        rows.append(
            {
                "帧": b["frame"],
                "线速 mm/s": round(speed, 3),
                "角速 °/s": round(angle, 3),
                "提示": alarm,
            }
        )
    im = Image.new("RGB", (900, 320), "#14212b")
    pen = ImageDraw.Draw(im)

    def y(x):
        return 290 - 233 * x / max(max(values), limit)

    pen.line((20, y(limit), 880, y(limit)), fill="#e18862", width=2)
    pen.text(
        (20, 13),
        f"CAMERA    DEG / S      PEAK {max(values):.1f}      LIMIT {limit:g}",
        fill="#eeeeee",
    )
    pen.line(
        [(20 + i * 860 / max(1, len(values) - 1), y(x)) for i, x in enumerate(values)],
        fill="#6cd4c5",
        width=3,
    )
    im.save(ctx.out / "angular.png")
    dump(ctx.out, "speed.json", rows)
    return dict(
        summary=f"{bad} 帧需要检查 · 角速度峰值 {max(values):.2f} °/s",
        rows=rows,
        data=dict(bad=bad),
    )
