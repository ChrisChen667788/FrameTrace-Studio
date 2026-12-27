from .n073 import *

SPEC = spec(
    "双坐标系逐帧投影",
    "独立用焦距和欧拉角回算 24 个带轴标的标定点，与原始机位比较。近裁面穿越或大于一像素即拒收。",
    option("width", "回读基准宽度", "1920", "3840", "1280"),
    kind="cad",
)


def project_ue(k, pt, near, w):
    yaw, pitch = map(math.radians, (k["yaw"], k["pitch"]))
    c, s = math.cos(yaw), math.sin(yaw)
    a, b = math.cos(pitch), math.sin(pitch)
    x, y, z = v300.sub(pt, [k["x"], k["y"], k["z"]])
    along = x * c + y * s
    depth = along * a + z * b
    need(depth > near, "标定点进入近裁面，无法交接")
    scale = k["lens_mm"] * w / k.get("sensor_mm", 36) / depth
    return [w * 0.5 + (y * c - x * s) * scale, w * 9 / 32 - (z * a - along * b) * scale]


def compare(rig, doc, w, scale):
    pts = [
        (f"{label}{i:+d}", [i * scale if j == axis else 0 for j in range(3)])
        for axis, label in enumerate("XYZ")
        for i in (*range(-4, 0), *range(1, 5))
    ]
    rows = []
    need(len(rig["track"]) == len(doc["keys"]), "帧数不一致")
    for f, k in zip(rig["track"], doc["keys"]):
        for key, p in pts:
            u, v = v300.project(f, p)
            crop = doc.get("crop", 1)
            expected = [
                (0.5 + crop * (u - 0.5)) * w,
                (0.5 + crop * (v - 0.5)) * w * 9 / 16,
            ]
            q = ue(p, doc["offset_cm"])
            xy = project_ue(k, q, doc["near_cm"], w)
            err = math.dist(xy, expected)
            need(err <= 1, f"帧 {k['frame']} {key} 超差 {err:.2f} px")
            rows.append(
                dict(frame=k["frame"], point=key, world_cm=q, xy=expected, error=err)
            )
    return rows


def xdoc(ctx):
    r = latest(ctx, "n073")["exchange"]
    need(r["rig"] == latest(ctx, "n053")["sha256"], "机位已有更新")
    return r


def run(ctx, d):
    doc = xdoc(ctx)
    width = int(d["width"])
    scale = min(v300.features(ctx.project.params)[:2]) / 32
    rows = compare(latest(ctx, "n053")["rig"], doc, width, scale)
    dump(ctx, "projection.json", rows)
    peak = max(r["error"] for r in rows)
    return result(
        f"{len(rows)} 次投影 · 最大误差 {peak:.3g} px",
        warnings=["同一几何的数学投影，不等同引擎实测"],
        peak=peak,
        width=width,
        count=len(rows),
        source=fingerprint(doc),
        sha256=digest(ctx.out / "projection.json"),
        ue_verified=False,
    )
