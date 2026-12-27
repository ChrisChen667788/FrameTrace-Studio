"""Millimetre-space camera rail; projection sensor is landscape, 36 mm."""

import hashlib
import json
import math

from ..cad import features


def number(k, label, default, lo, hi, integer=False):
    return dict(
        key=k,
        label=label,
        type="number",
        default=default,
        min=lo,
        max=hi,
        **({"step": 1} if integer else {}),
    )


def choice(k, label, *vals):
    return dict(key=k, label=label, type="select", options=list(vals), default=vals[0])


def spec(title, hint, *fields):
    return dict(title=title, hint=hint, kind="cad", fields=list(fields))


def file(k, label, accept, required=True):
    return dict(
        key=k, label=label, type="file", default=None, accept=accept, required=required
    )


def val(x, lo, hi, integer=False):
    if type(x) not in (int, float) or not lo <= x <= hi or (integer and int(x) != x):
        raise ValueError(
            f"数值须在 {lo} 至 {hi} 范围内" + ("且为整数" if integer else "")
        )
    return int(x) if integer else x


def vec(x, n=3, lim=1e6):
    if not isinstance(x, (list, tuple)) or len(x) != n:
        raise ValueError(f"需要 {n} 个分量")
    return [val(v, -lim, lim) for v in x]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def dump(out, name, obj):
    (out / name).write_text(
        json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8"
    )


def dot(a, b):
    return sum(i * j for i, j in zip(a, b))


def sub(a, b):
    return [x - y for x, y in zip(a, b)]


def cross(a, b):
    return [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]


def unit(a):
    length = math.hypot(*a)
    if length < 1e-9:
        raise ValueError("相机方向与上向重合或机位重合")
    return [v / length for v in a]


def basis(frame):
    f = unit(sub(frame["at"], frame["eye"]))
    r = unit(cross(f, [0, 1, 0]))
    return f, r, cross(r, f)


def project(frame, pt):
    f, r, u = basis(frame)
    ray = sub(pt, frame["eye"])
    z = dot(f, ray)
    if z <= 1e-6:
        raise ValueError("特征不在相机前方")
    scale = frame["lens"] / 36 / z
    return [0.5 + dot(ray, r) * scale, 0.5 - dot(ray, u) * scale * 16 / 9]


def anchor(p, id):
    w, h, r, xy = features(p)
    n = val(id, 0, len(xy), True)
    if not n:
        return [0, 0, 0]
    return [*xy[n - 1], p["thickness"] / 2]


SPEC = spec(
    "特征锁定环绕轨道",
    "中心为 0，安装孔从 1 编号。使用零件最大尺寸的倍数定义距离，画幅锁定 16:9、24 fps。",
    number("target", "锁定特征", 0, 0, 200, True),
    number("a", "起始方位 °", -52, -175, 175),
    number("b", "结束方位 °", 32, -175, 175),
    number("pitch", "起始仰角 °", 14, -65, 65),
    number("lift", "结束仰角 °", 25, -65, 65),
    number("start", "起距倍数", 3.65, 1, 12),
    number("end", "末距倍数", 4.25, 1, 12),
    number("lens", "镜头焦距 mm", 62, 16, 160),
    number("frames", "总帧数", 84, 2, 288, True),
)


def rail(p, d):
    for field in SPEC["fields"]:
        val(d[field["key"]], field["min"], field["max"], "step" in field)
    target = anchor(p, d["target"])
    size = max(*features(p)[:2], p["thickness"])
    result = []
    count = int(d["frames"])
    for i in range(count):
        t = i / (count - 1)
        smooth = t**3 * (10 + t * (-15 + 6 * t))

        def tween(a, b):
            return d[a] + smooth * (d[b] - d[a])

        yaw, pitch = map(math.radians, [tween("a", "b"), tween("pitch", "lift")])
        radius = tween("start", "end") * size
        ray = [
            math.sin(yaw) * math.cos(pitch),
            math.sin(pitch),
            math.cos(yaw) * math.cos(pitch),
        ]
        eye = [x + v * radius for x, v in zip(target, ray)]
        result.append(dict(frame=i, eye=eye, at=target, lens=d["lens"]))
    return dict(fps=24, unit="mm", sensor=36, track=result)


def get(ctx):
    v = ctx.latest("v300")
    if v:
        return v["data"]
    return rail(ctx.project.params, {f["key"]: f["default"] for f in SPEC["fields"]})


def run(ctx, d):
    data = rail(ctx.project.params, d)
    dump(ctx.out, "rail.json", data)
    return dict(
        summary=f"已锁定特征 {d['target']}，共 {len(data['track'])} 帧",
        rows=[
            {
                "帧": f["frame"],
                "相机位置 mm": str([round(v, 2) for v in f["eye"]]),
                "焦距": f["lens"],
            }
            for f in data["track"]
        ],
        data=data,
    )
