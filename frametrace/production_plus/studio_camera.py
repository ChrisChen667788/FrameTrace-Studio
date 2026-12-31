"""Ideal pinhole and raster planning. All distances in millimetres unless labelled."""

import math

from ..production_lab.post_base import csv_bytes, real, require, schema, seq, whole
from .base import Result, Task


def output(name, title, rows, warnings=None, **extra):
    return Result(
        title,
        dict(rows=rows, **extra),
        warnings or [],
        {name + ".csv": csv_bytes(rows[0].keys(), [r.values() for r in rows])},
    )


def size(x):
    return real(x, 0.01, 1e7, "尺寸")


def pair(p):
    return [real(t) for t in seq(p, 2, 2)]


def compose(d):
    w, h = map(size, seq(d["subject"], 2, 2))
    sw, sh = map(size, seq(d["sensor"], 2, 2))
    fill = 1 - real(d["margin"], 0, 45, "单边留白") / 50
    rows = []
    for f in seq(d["lenses"]):
        f = size(f)
        z = f * max(w / sw, h / sh) / fill
        rows.append(
            {
                "lens": f,
                "distance_mm": z,
                "frame_w": sw * z / f,
                "frame_h": sh * z / f,
                "fill_x": w * f / (sw * z),
                "fill_y": h * f / (sh * z),
            }
        )
    return output(
        "framing",
        "按正面矩形主体求各镜头最短构图距离",
        rows,
        ["忽略畸变、最近对焦距离和物体厚度。"],
    )


def disparity(d):
    b = size(d["baseline"])
    f = size(d["lens"])
    sw = size(d["sensor"])
    width = whole(d["width"], 1, 32768, "画幅宽")
    origin = size(d["screen"])
    limit = size(d["limit"])
    rows = []
    for z in seq(d["depths"]):
        delta = width * f * b / sw * (1 / size(z) - 1 / origin)
        rows.append(
            {
                "depth": z,
                "px": delta,
                "pct": delta * 100 / width,
                "over": abs(delta) > limit,
            }
        )
    n = sum(r["over"] for r in rows)
    return output(
        "parallax",
        f"{n} 个深度超出指定视差",
        rows,
        ["平行双机几何估算，仅按输入阈值标记。"],
        over=n,
    )


def vanishing(d):
    cx, cy = pair(d["principal"])
    ax, ay = pair(d["first"])
    bx, by = pair(d["second"])
    f2 = -((ax - cx) * (bx - cx) + (ay - cy) * (by - cy))
    require(f2 > 1e-8, "两灭点与主点无法得到正焦距，检查正交假设")
    f = math.sqrt(f2)
    angle = (math.degrees(math.atan2(by - ay, bx - ax)) + 90) % 180 - 90
    w = whole(d["width"], 1, 65536)
    row = {"focal_px": f, "horizon_deg": angle, "focal_mm": f * size(d["sensor"]) / w}
    return output(
        "lens-estimate",
        f"估计焦距 {row['focal_mm']:.2f} mm",
        [row],
        ["要求两组水平直线在实物中相互垂直、方形像素且已去畸变。"],
    )


def desqueeze(d):
    w, h = (whole(v, 2, 32768) for v in seq(d["raster"], 2, 2))
    ratio = real(d["squeeze"], 1, 4)
    p, q = (whole(v, 1, 10000) for v in seq(d["aspect"], 2, 2))
    g = math.gcd(p, q)
    p, q = p // g, q // g
    full = round(w * ratio / 2) * 2
    k = min(full // p, h // q) // 2 * 2
    require(k > 0, "还原后容不下指定比例的偶数尺寸")
    cw, ch = p * k, q * k
    x, y = (full - cw) // 2, (h - ch) // 2
    row = {
        "width": full,
        "height": h,
        "left": x,
        "top": y,
        "crop_width": cw,
        "crop_height": ch,
    }
    return output(
        "desqueeze",
        f"还原后居中裁至 {cw} × {ch}",
        [row],
        filter=f"scale={full}:{h},setsar=1,crop={cw}:{ch}:{x}:{y}:exact=1",
    )


def crossing(d):
    a, b = map(pair, seq(d["axis"], 2, 2))
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    require(length > 1e-6, "动作轴两端不得重合")
    margin = real(d["deadzone"], 0)
    rows = []
    last = 0
    for i, (x, y) in enumerate(map(pair, seq(d["shots"], 2)), 1):
        dist = ((x - a[0]) * dy - (y - a[1]) * dx) / length
        side = 1 if dist > margin else -1 if dist < -margin else 0
        rows.append(
            {"shot": i, "right_mm": dist, "side": side, "crossed": last * side < 0}
        )
        if side:
            last = side
    n = sum(r["crossed"] for r in rows)
    return output("axis", f"发现 {n} 次跨轴，需人工复看相邻景别", rows, crossings=n)


def blur(d):
    fps = real(d["fps"], 1, 1000)
    exposure = real(d["angle"], 0.01, 360) / (360 * fps)
    limit = size(d["max_px"])
    rows = []
    for v in seq(d["speeds"]):
        speed = abs(real(v))
        rows.append(
            {
                "px_s": v,
                "trail_px": speed * exposure,
                "over": speed * exposure > limit,
                "max_angle": min(360, 360 * fps * limit / speed) if speed else 360,
            }
        )
    return output(
        "blur", f"单帧曝光 {1000 * exposure:.3f} ms", rows, exposure_ms=1000 * exposure
    )


def layers(d):
    shift = real(d["shift"])
    f = size(d["lens"]) / size(d["sensor"]) * whole(d["width"], 1, 32768)
    ref = size(d["reference"])
    rows = []
    for z in seq(d["depths"]):
        x = -shift * f / size(z)
        offset = x + shift * f / ref
        rows.append(
            {
                "depth": z,
                "motion_px": x,
                "relative_px": offset,
                "left_pad": math.ceil(max(0, offset)),
                "right_pad": math.ceil(max(0, -offset)),
            }
        )
    return output(
        "layers",
        "按横移量计算每层相对位移和补画宽度",
        rows,
        ["数字平移对齐参考层，假定镜头方向固定，各层平行于画幅。"],
    )


def backproject(d):
    w, h = [whole(n, 1, 65536) for n in seq(d["raster"], 2, 2)]
    focal = size(d["focal_px"])
    a, b, c, e = [real(v) for v in seq(d["plane"], 4, 4)]
    require(math.hypot(a, b, c) > 1e-8, "平面法向量不能为零")
    rows = []
    for u, v in map(pair, seq(d["pixels"])):
        require(0 <= u <= w and 0 <= v <= h, "取样点在画面外")
        x = (u - w / 2) / focal
        y = (h / 2 - v) / focal
        dot = a * x + b * y - c
        require(abs(dot) > 1e-8, "视线平行于目标平面")
        depth = -e / dot
        require(0 < depth <= 1e7, "交点位于相机后方或过远")
        rows.append({"u": u, "v": v, "x": x * depth, "y": y * depth, "z": -depth})
    return output("ray-plane", "以光心为原点反算画点的平面坐标", rows)


def spline(d):
    p = [[real(x) for x in seq(v, 3, 3)] for v in seq(d["points"], 4, 4)]
    n = whole(d["frames"], 2, 2000)
    fps = real(d["fps"], 1, 240)
    prev = None
    rows = []
    total = 0
    for i in range(n):
        u = i / (n - 1)
        v = 1 - u
        xyz = [
            sum(x * k for x, k in zip(axis, [v**3, 3 * v * v * u, 3 * v * u * u, u**3]))
            for axis in zip(*p)
        ]
        velocity = [
            3
            * (v * v * (b - a) + 2 * v * u * (c - b) + u * u * (e - c))
            * fps
            / (n - 1)
            for a, b, c, e in zip(*p)
        ]
        if prev is not None:
            total += math.dist(prev, xyz)
        rows.append(
            {
                "frame": i,
                "x": xyz[0],
                "y": xyz[1],
                "z": xyz[2],
                "mm_s": math.hypot(*velocity),
                "distance": total,
            }
        )
        prev = xyz
    return output(
        "bezier",
        f"三次贝塞尔轨迹共 {n} 帧，采样折线长 {total:.1f} mm",
        rows,
        ["曲线按参数均匀采样，非等距。折线长度随采样密度变化。"],
        distance=total,
    )


def crop(d):
    w = whole(d["width"], 2, 65536)
    cw = whole(d["crop"], 1, w)
    limit = whole(d["speed"], 0, w, "每帧位移上限")
    margin = whole(d["padding"], 0, cw // 2, "保护边距")
    bounds = []
    for i, s in enumerate(schema(d["boxes"], "left right", hi=2000)):
        l = whole(s["left"], 0, w - 1)
        r = whole(s["right"], l + 1, w)
        lo = max(0, r + margin - cw)
        hi = min(w - cw, l - margin)
        require(lo <= hi, f"第 {i} 帧无法容纳保护区")
        bounds.append([lo, hi, (l + r - cw) // 2])
    # Propagate feasible future positions backward, then aim at the local centre.
    for i in range(len(bounds) - 2, -1, -1):
        a, b, _ = bounds[i + 1]
        lo, hi, aim = bounds[i]
        lo, hi = max(lo, a - limit), min(hi, b + limit)
        require(lo <= hi, f"第 {i} 帧起无法在限速内跟随")
        bounds[i] = [lo, hi, aim]
    rows = []
    x = 0
    for i, (lo, hi, aim) in enumerate(bounds):
        if i:
            lo, hi = max(lo, x - limit), min(hi, x + limit)
        x = max(lo, min(aim, hi))
        rows.append({"frame": i, "left": x, "right": x + cw})
    return output("portrait", f"为 {len(rows)} 帧生成限速横裁轨迹", rows)


LENS = ("焦距 mm", 50)
SENSOR = ("感光面宽 mm", 36)
WIDTH = ("画幅宽 px", 1920)
DEPTHS = ("各层深度 mm", [1200, 2400, 4800])
FPS = ("帧率", 24)


def features():
    return [
        Task(
            311,
            "留白反推机距",
            "按主体宽高和四边最小留白，比较多支镜头的构图距离",
            {
                "subject": ("主体宽高 mm", [1200, 900]),
                "sensor": ("有效感光面宽高 mm", [36, 24]),
                "margin": ("每边留白百分比", 10),
                "lenses": ("候选焦距 mm", [24, 35, 50]),
            },
            compose,
            "每个方案主体高占画面 80%",
            "拒绝零焦距",
        ),
        Task(
            312,
            "双机立体视差",
            "平行机位在指定深度会聚后比较不同景物的像素视差",
            {
                "lens": LENS,
                "sensor": SENSOR,
                "width": WIDTH,
                "depths": DEPTHS,
                "baseline": ("机位间距 mm", 30),
                "screen": ("零视差深度 mm", 2400),
                "limit": ("绝对视差提示线 px", 20),
            },
            disparity,
            "2400 mm 层视差为零，近远层符号相反",
            "拒绝非正深度",
        ),
        Task(
            313,
            "正交灭点估焦",
            "用两组正交方向的灭点估算焦距和地平线倾斜",
            {
                "first": ("第一灭点 xy px", [-40, 540]),
                "second": ("第二灭点 xy px", [1960, 540]),
                "principal": ("主点 xy px", [960, 540]),
                "sensor": SENSOR,
                "width": WIDTH,
            },
            vanishing,
            "还原焦距 1000 px，地平线水平",
            "无正焦距解时拒绝",
        ),
        Task(
            314,
            "变形宽银幕还原",
            "水平解挤后求指定宽高比的最大偶数裁框，输出 FFmpeg 滤镜参数",
            {
                "raster": ("原始宽高 px", [1920, 1080]),
                "squeeze": ("水平还原倍数", 2),
                "aspect": ("成片宽高比整数对", [24, 10]),
            },
            desqueeze,
            "裁出 2592 × 1080",
            "拒绝过窄导致无偶数解的比例",
        ),
        Task(
            315,
            "动作轴连续性",
            "按俯视平面的有向动作轴识别跨侧切镜，轴上机位延用上次方向",
            {
                "axis": ("动作轴起终点 xy，单位 mm", [[0, 0], [1000, 0]]),
                "shots": (
                    "拍摄顺序的机位 xy，单位 mm",
                    [[100, 300], [500, 1], [900, -400]],
                ),
                "deadzone": ("中性带半宽 mm", 10),
            },
            crossing,
            "第 3 镜被列为待复看",
            "拒绝重合轴端",
        ),
        Task(
            316,
            "运动拖影预算",
            "按快门角和像素速度计算曝光拖影及角度上限",
            {
                "fps": FPS,
                "angle": ("快门角度", 180),
                "speeds": ("主体像素速度 px/s", [0, 96, 240]),
                "max_px": ("允许拖影 px", 3),
            },
            blur,
            "240 px/s 时估算拖影 5 px",
            "拒绝快门超过一整周",
        ),
        Task(
            317,
            "横移分层补画",
            "对齐一层后，给出近远景相对横移与两侧补画需求",
            {
                "shift": ("向右移动 mm", 90),
                "lens": LENS,
                "sensor": SENSOR,
                "width": WIDTH,
                "reference": ("对齐层深度 mm", 2400),
                "depths": DEPTHS,
            },
            layers,
            "近景向左移 100 px，右侧需补画",
            "拒绝对齐层在光心后",
        ),
        Task(
            318,
            "画点回投平面",
            "按针孔相机求屏幕坐标射线与指定三维平面的交点",
            {
                "raster": ("宽高 px", [1920, 1080]),
                "focal_px": ("像素焦距", 960),
                "plane": (
                    "相机系平面 ax+by+cz+d=0，输入四系数，长度 mm",
                    [0, 0, 1, 2000],
                ),
                "pixels": ("屏幕 xy px", [[960, 540], [1440, 300]]),
            },
            backproject,
            "中心点回投至负 Z 轴 2000 mm 处",
            "拒绝平行射线或背面交点",
        ),
        Task(
            319,
            "贝塞尔摇臂路径",
            "由起终点及双控制柄求逐帧位置、解析速度和采样路程",
            {
                "points": (
                    "起点、两个控制点、终点 xyz mm",
                    [[0, 0, 0], [100, 0, 0], [100, 200, 0], [100, 200, 300]],
                ),
                "frames": ("含首尾帧数", 49),
                "fps": FPS,
            },
            spline,
            "首尾坐标不动，起步速度 150 mm/s",
            "拒绝缺失控制点",
        ),
        Task(
            320,
            "竖版跟随裁框",
            "向前预判逐帧主体范围，在位移上限内避开裁断",
            {
                "width": WIDTH,
                "crop": ("裁框宽 px", 600),
                "speed": ("每帧位移上限 px", 40),
                "padding": ("左右保护边距 px", 20),
                "boxes": (
                    "连续各帧主体横向左右边界 px",
                    [{"left": l, "right": l + 300} for l in [400, 530, 650, 720]],
                ),
            },
            crop,
            "所有帧主体均在保护区内，位移不超过 40 px",
            "限速无法跟随时指出帧位",
        ),
    ]
