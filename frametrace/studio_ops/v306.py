import math

from .v300 import dump, get, number, spec, val

SPEC = spec(
    "焦段与景深核算",
    "按最新轨道或默认轨道估算景深。薄透镜近似为拍摄参考，不会直接修改渲染景深。",
    number("sensor", "传感器宽 mm", 36, 6, 70),
    number("aperture", "光圈值 f/", 8, 0.8, 64),
    number("coc", "容许弥散圆 mm", 0.03, 0.001, 0.1),
)


def focus(f, d):
    lens = f["lens"]
    s = math.dist(f["eye"], f["at"])
    if s <= lens:
        raise ValueError(f"第 {f['frame']} 帧对焦距离不能小于或等于焦距")
    hf = lens * lens / (val(d["aperture"], 0.8, 64) * val(d["coc"], 0.001, 0.1))
    return {
        "帧": f["frame"],
        "物距 mm": round(s, 2),
        "近界 mm": round(hf * s / (hf + s - lens), 2),
        "远界 mm": round(hf * s / (hf - s + lens), 2) if s < hf + lens else "∞",
        "水平视角 °": round(
            math.degrees(2 * math.atan(val(d["sensor"], 6, 70) / (2 * lens))), 3
        ),
    }


def run(ctx, d):
    rows = [focus(f, d) for f in get(ctx)["track"]]
    dump(ctx.out, "focus.json", rows)
    return dict(summary=f"逐帧估算完成 · {len(rows)} 处焦点", rows=rows)
