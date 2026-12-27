"""Spotlight rig with C2 standstills, tied to millimetre-space features."""

from .n045 import *
from . import v300, v301, v302
from PIL import Image, ImageDraw
import tempfile

KEYS = [
    dict(frame=0, yaw=-38, pitch=16, lens=56, radius=3.6, target=0),
    dict(frame=36, yaw=12, pitch=25, lens=64, radius=2.95, target=1),
    dict(frame=71, yaw=38, pitch=7, lens=70, radius=2.35, target=1),
]
SPEC = spec(
    "对象跟焦与分段推轨",
    "逐行设定关键帧、方位、仰角、焦距、距离倍数及对象。0 为中心，1 起为安装孔，剪切点 cut 为 true 时直接跳切。最多 60 秒。",
    grid("keys", "拍摄曲线 · 24 fps", KEYS),
    option("mode", "速度曲线", "柔和停靠", "匀速", "滑动变焦"),
    num("threshold", "连续段内每帧最大视轴转角（度）", 3, 0.1, 90),
    num("jump", "单帧焦距变化警示（毫米）", 3, 0.1, 100),
    kind="cad",
)


def make(p, keys, mode):
    need(mode in SPEC["fields"][1]["options"], "无效运动")
    size = max(*v300.features(p)[:2], p["thickness"])
    track = []
    cuts = []
    last = -1
    for k in seq(keys, 80):
        f = whole(k["frame"], 0, 1439)
        need(
            f > last and (last >= 0 or f == 0) and type(k.get("cut", False)) == bool,
            "从第 0 帧开始，关键帧严格递增",
        )
        target = v300.anchor(p, k["target"])
        end = [
            real(k["yaw"], -175, 175),
            real(k["pitch"], -70, 70),
            real(k["radius"], 0.5, 14),
            real(k["lens"], 16, 160),
            *target,
        ]
        if last == -1:
            start = end
            cuts.append(0)
        elif k.get("cut"):
            cuts.append(f)
        for i in range(last + 1, f + 1):
            t = (i - last) / (f - last)
            if k.get("cut"):
                t = float(i == f)
            elif mode != "匀速":
                t = t**3 * (10 + t * (-15 + t * 6))
            yaw, pitch, r, lens, *at = [a + t * (b - a) for a, b in zip(start, end)]
            if mode == "滑动变焦":
                lens = r * keys[0]["lens"] / keys[0]["radius"]
                real(lens, 16, 160)
            y, q = map(math.radians, (yaw, pitch))
            eye = [
                a + r * size * b
                for a, b in zip(
                    at,
                    (math.sin(y) * math.cos(q), math.sin(q), math.cos(y) * math.cos(q)),
                )
            ]
            track.append(
                dict(
                    frame=i,
                    eye=eye,
                    at=at,
                    lens=lens,
                    focus=r * size,
                    speed=0 if i in cuts else math.dist(eye, track[-1]["eye"]) * 24,
                )
            )
        start = end
        last = f
    need(last > 0, "至少两个关键帧")
    return dict(
        unit="mm", fps=24, sensor=36, cuts=cuts, track=track, part=fingerprint(p)
    )


def continuity(doc, threshold, jump):
    warnings = []
    for a, b in zip(doc["track"], doc["track"][1:]):
        if b["frame"] in doc["cuts"]:
            continue
        vec = lambda row: [
            (v - u) / row["focus"] for v, u in zip(row["at"], row["eye"])
        ]
        angle = math.degrees(
            math.acos(max(-1, min(1, sum(u * v for u, v in zip(vec(a), vec(b))))))
        )
        lens = abs(a["lens"] - b["lens"])
        if angle > threshold or lens > jump:
            warnings.append(dict(frame=b["frame"], angle=angle, lens=lens))
    return warnings


def run(ctx, d):
    doc = make(ctx.project.params, d["keys"], d["mode"])
    jumps = continuity(
        doc, real(d.get("threshold", 3), 0.1, 90), real(d.get("jump", 3), 0.1, 100)
    )
    dump(ctx, "continuity.json", jumps)
    dump(ctx, "rig.json", dict(curves=d, **doc))
    image = Image.new("RGB", (960, 360), "#0e1927")
    draw = ImageDraw.Draw(image)
    for j, channel in enumerate(("speed", "focus", "lens")):
        values = [p[channel] for p in doc["track"]]
        peak = max(values) or 1
        draw.line(
            [
                (132 + 796 * i / (len(values) - 1), 108 + 116 * j - 88 * v / peak)
                for i, v in enumerate(values)
            ],
            ["#86edd1", "#eeaf7f", "#8dc3ff"][j],
            3,
        )
        draw.text((16, 40 + 116 * j), f"{channel}\n{peak:.1f} max")
    image.save(ctx.out / "velocity.png")
    return result(
        f"{len(doc['track'])} 帧 · {len(doc['cuts'])} 个连续段",
        [
            {
                "帧": k["frame"],
                "焦距": round(doc["track"][k["frame"]]["lens"], 2),
                "焦点距离 mm": round(doc["track"][k["frame"]]["focus"], 2),
            }
            for k in d["keys"]
        ],
        warnings=[
            f"F{x['frame']} · 视轴 {x['angle']:.1f}° · 焦距变化 {x['lens']:.1f} mm"
            for x in jumps[:30]
        ],
        rig=doc,
        jumps=jumps,
        sha256=fingerprint(doc),
    )
