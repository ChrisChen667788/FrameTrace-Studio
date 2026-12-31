"""Build a 28 s private teaching reel from verified 24 fps assembly shots."""

import argparse
import itertools
import math
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageStat

from frametrace.process_review import image_stats, metrics
from frametrace.process_shot import KEYS
from frametrace.steam_stage import expansion
from tools.assemble_routed_film import probe
from tools.direct_scene import save
from tools.process_flow import frame as diagram
from tools.process_flow import rates
from tools.process_reel import read
from tools.render_scene import digest
from tools.verify_assembly import require

SIZE = (1280, 720)
WHITE = "#F4F8FA"
AQUA = "#74E6EB"
GOLD = "#FFCB75"
MIST = "#C3D2DB"
SHOTS = ("mill", "charge", "turbine", "steam")
TITLES = {
    "site": ("01   /   磨矿现场", "从一台球磨机看起", "现场照片", "磨矿与分级"),
    "mill": (
        "01   /   磨矿现场",
        "筒体转动，带起磨球和矿石",
        "教学慢放",
        "筒体    3.5 rpm",
    ),
    "charge": (
        "01   /   湿磨剖面",
        "磨球落下，冲击和研磨矿石",
        "运动示意",
        "矿石颗粒  ·  磨球  ·  矿浆",
    ),
    "turbine": (
        "02   /   汽轮机拆检",
        "转子移出后，可以看清成排的动叶",
        "检修展示",
        "慢转示意    6 rpm",
    ),
    "steam": (
        "02   /   通流原理",
        "静叶导流，蒸汽推动动叶做功",
        "独立剖面示意",
        "金色静叶   /   银色动叶",
    ),
}
ORDER = (
    ("site", 72),
    ("mill", 96),
    ("charge", 96),
    ("flow", 120),
    ("turbine", 96),
    ("steam", 96),
    ("energy", 96),
)


def smooth(t):
    t = max(0, min(1, t))
    return t * t * (3 - 2 * t)


def curve(means):
    """Smooth the meter over one second on each side to avoid pumping."""
    if len(means) != 96 or any(
        not math.isfinite(x) or not 0 <= x <= 255 for x in means
    ):
        raise ValueError("亮度测量无效")
    values = []
    for i in range(96):
        avg = (
            sum(means[max(0, min(i + j, 95))] * (25 - abs(j)) for j in range(-24, 25))
            / 625
        )
        values.append(round(max(-9, min(23, 0.70 * (109 - avg))), 3))
    return values


def tone(image, amount):
    # The white anchor stays fixed. The lift falls off smoothly in the shadows.
    table = []
    for v in range(256):
        t = v / 255
        boost = amount * 4 * t * (1 - t) + max(0, amount) * 0.35 * (1 - t) ** 3
        if amount > 0:
            boost *= smooth((234 - v) / 76)
        table.append(max(0, min(255, round(v + boost))))
    return image.point(table * 3)


@lru_cache(maxsize=32)
def font(path, sz, bold):
    return ImageFont.truetype(path, sz, index=11 if bold else 7)


def caption(draw, path, x, y, text, sz, col=WHITE, bold=False, anchor="lm"):
    f = font(path, sz, bold)
    box = draw.textbbox((x, y), text, font=f, anchor=anchor)
    require(0 <= box[0] < box[2] <= 1280 and 0 <= box[1] < box[3] <= 720, "字幕越界")
    draw.text((x, y), text, fill=col, font=f, anchor=anchor)


@lru_cache(maxsize=2)
def shade(title):
    base = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    d = ImageDraw.Draw(base)
    for y in range(720):
        opacity = max(0.87 * smooth((y - 495) / 202), 0.68 * smooth((131 - y) / 129))
        if title:
            opacity = max(opacity, 0.14)
        d.line((0, y, 1279, y), (2, 12, 20, round(255 * opacity)))
    return base


def overlay(im, path, shot, i):
    strap, title, mode, side = TITLES[shot]
    accent = GOLD if shot in ("site", "mill", "charge") else AQUA
    frame = Image.alpha_composite(im.convert("RGBA"), shade(shot == "site")).convert(
        "RGB"
    )
    d = ImageDraw.Draw(frame)
    d.rectangle((54, 46, 78, 50), accent)
    caption(d, path, 92, 48, strap, 19, WHITE, True)
    caption(d, path, 1224, 48, mode, 18, WHITE, False, "rm")
    caption(d, path, 54, 616, title, 44 if shot == "site" else 36, WHITE, True)
    caption(d, path, 55, 668, side, 20, accent)
    if shot == "steam":
        caption(
            d, path, 1224, 668, "暖 → 冷    表示蒸汽比总焓降低", 18, WHITE, False, "rm"
        )
    if shot == "charge":
        caption(d, path, 1224, 668, "运动轨迹与液面为简化模型", 18, WHITE, False, "rm")
    if shot == "site":
        d.line(
            (55, 565, 55 + round(122 * smooth((i + 1) / 32)), 565), fill=accent, width=3
        )
    return frame


def energy_card(path, i, energy):
    require(energy == expansion(), "示例功率与能量表不一致")
    h = energy["total_enthalpy_kj_kg"]
    power = energy["stage_kw"]
    panel = Image.new("RGB", SIZE, "#0B1721")
    d = ImageDraw.Draw(panel)
    caption(d, path, 55, 63, "蒸汽的能量去了哪里？", 36, WHITE, True)
    caption(
        d, path, 1225, 65, "稳态绝热示例   /   质量流量 2 kg/s", 20, MIST, False, "rm"
    )
    d.line((55, 111, 1225, 111), fill="#2C414E")
    caption(d, path, 55, 160, "蒸汽比总焓    kJ/kg", 19, MIST)
    colors = [GOLD, "#F9E6B9", "#A7E7E9", AQUA]
    points = [(92 + j * 350, 229 + round((h[0] - v) * 0.53)) for j, v in enumerate(h)]
    for j, (x, y) in enumerate(points):
        d.line((x, y + 18, x, 468), fill="#243A46")
        caption(d, path, x, y - 32, f"{h[j]:g}", 27, WHITE, True, "mm")
        caption(
            d,
            path,
            x,
            492,
            ("入口", "一级出口", "二级出口", "三级出口")[j],
            18,
            MIST,
            False,
            "mm",
        )
        if j:
            x0, y0 = points[j - 1]
            t = smooth((i - 9 * (j - 1) + 1) / 23)
            d.line((x0, y0, x, y), fill="#2D4350", width=3)
            d.line(
                (x0, y0, x0 + t * (x - x0), y0 + t * (y - y0)), fill=colors[j], width=5
            )
            caption(
                d,
                path,
                (x0 + x) / 2,
                (y0 + y) / 2 + 60,
                f"输出 {power[j - 1]:g} kW",
                22,
                colors[j - 1],
                True,
                "mm",
            )
    for col, (x, y) in zip(colors, points, strict=True):
        d.ellipse((x - 10, y - 10, x + 10, y + 10), col)
        d.ellipse((x - 4, y - 4, x + 4, y + 4), "#0B1721")
    d.line((55, 542, 1225, 542), fill="#2C414E")
    caption(d, path, 55, 599, "轴功率   =   2 × (3200 − 2870)", 30, WHITE, True)
    caption(d, path, 1225, 599, f"{energy['shaft_kw']:g} kW", 44, AQUA, True, "rm")
    caption(
        d,
        path,
        55,
        670,
        "比总焓包含动能项。示例忽略高差和机械损失，未使用现场数据。",
        18,
        MIST,
    )
    # A single moving point follows the plotted level, not an absolute trajectory.
    j = min(2, i // 32)
    t = (i % 32) / 32
    a, b = points[j : j + 2]
    x, y = (round(p + (q - p) * t) for p, q in zip(a, b, strict=True))
    d.ellipse((x - 5, y - 5, x + 5, y + 5), WHITE)
    return panel


def audit(clips):
    require(len(clips) == 4, "需要四个已核验的分镜")
    assets = {}
    for name, root in zip(SHOTS, clips, strict=True):
        proof = read(root, "verified.json")
        task = read(root, "task.json")
        reopened = read(root, "reopened.json")
        clip = read(root, "clip.json")
        settings = read(root, "scene.json")
        require(
            settings["task"] == digest(root / "task.json")
            and settings["scene"] == proof["scene"],
            "渲染参数或工程已变化",
        )
        require(
            reopened["shot"] == task["shot"] == name
            and reopened["scene"] == proof["scene"] == digest(root / "scene.blend"),
            "工程或镜头顺序错误",
        )
        require(
            proof["clip"] == digest(root / "film.mp4") == clip["sha256"]
            and len(clip["samples"]) == proof["timing"]["frames"] == 96,
            "成片变更",
        )
        require(
            reopened["external_paths"] == 0 and not proof["flash_candidates"],
            "需要先复核外部依赖或异常帧",
        )
        assets[name] = (root, clip, reopened, task)
    for a, b in (("mill", "charge"), ("turbine", "steam")):
        require(assets[a][3]["source"] == assets[b][3]["source"], "装配来源不同")
    require(
        assets["mill"][3]["finish"] == assets["charge"][3]["finish"], "涂装设置不一致"
    )
    expected = {"Mill.Drum", "Mill.Drive"}
    require(
        set(assets["mill"][2]["axes"]) == set(assets["charge"][2]["axes"]) == expected,
        "转轴缺失",
    )
    phase = {}
    for axis, last in assets["mill"][2]["axes"].items():
        first = assets["charge"][2]["axes"][axis]
        require(last["rpm"] == first["rpm"], "剪辑点转速不符")
        delta = first["first"] - last["last"] - last["rpm"] * math.tau / 1440
        phase[axis] = abs(math.remainder(delta, math.tau))
        require(phase[axis] < 1e-4, "镜头间转轴相位不连续")
    return assets, phase


def frames(assets, photo, path, report):
    with Image.open(photo) as src:
        cover = ImageOps.fit(
            ImageOps.exif_transpose(src).convert("RGB"),
            SIZE,
            method=Image.Resampling.LANCZOS,
        )
    for shot, n in ORDER:
        if shot == "site":
            for i in range(n):
                yield overlay(cover, path, shot, i)
        elif shot == "flow":
            report["streams"] = rates()
            for i in range(n):
                yield diagram(i, path)
        elif shot == "energy":
            energy = assets["steam"][2]["energy"]
            report["energy"] = energy
            for i in range(n):
                yield energy_card(path, i, energy)
        else:
            root, clip, _, _ = assets[shot]
            lut = curve([x["mean"] for x in clip["samples"]])
            snapshot = []
            luma = []
            for i, (sample, amount) in enumerate(
                zip(clip["samples"], lut, strict=True)
            ):
                source = root / "frames" / f"{i + 1:04d}.png"
                require(digest(source) == sample["sha256"], "分镜原图已经变化")
                with Image.open(source) as src:
                    graded = tone(src, amount)
                measured = image_stats(graded)
                if i + 1 in KEYS:
                    snapshot.append(measured)
                luma.append(measured["mean"])
                yield overlay(graded, path, shot, i)
            report[shot] = {
                "lut": lut,
                "post_metrics": metrics(snapshot),
                "peak_frame_step": max(abs(b - a) for a, b in itertools.pairwise(luma)),
                "source": clip["sha256"],
            }


def verify_composite(output, thumbnails):
    # Use pre-encode thumbnails to detect equal-length substitutions or reordering.
    stream = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-xerror",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-i",
            output,
            "-an",
            "-vf",
            "scale=160:90:flags=area:in_color_matrix=bt709,format=rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        timeout=180,
    )
    stride = 160 * 90 * 3
    require(len(stream) == len(thumbnails) * stride, "合成片帧数与分镜不符")
    errors = []
    for i, image in enumerate(thumbnails):
        out = Image.frombytes("RGB", (160, 90), stream[i * stride : (i + 1) * stride])
        error = sum(ImageStat.Stat(ImageChops.difference(image, out)).mean) / 3
        require(error < 4, f"合成片第 {i + 1} 帧与预期不符")
        errors.append(round(error, 5))
    return errors


def create(clips, photo, font_path, dest):
    assets, phase = audit(clips)
    report = {
        "join_errors_rad": phase,
        "photo_sha256": digest(photo),
        "timeline": ORDER,
    }
    dest.mkdir(mode=0o700)
    output = dest / "film.mp4"
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-n",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "1280x720",
        "-r",
        "24",
        "-i",
        "-",
        "-an",
        "-vf",
        "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
        "-colorspace",
        "bt709",
        "-color_range",
        "tv",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-threads",
        "4",
        "-crf",
        "14",
        "-movflags",
        "+faststart",
        output,
    ]
    thumbnails = []
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as writer:
        for index, im in enumerate(frames(assets, photo, str(font_path), report)):
            if index in (43, 120, 218, 327, 431, 522, 640):
                im.save(dest / f"{index:04d}.jpg", quality=94)
            thumbnails.append(im.resize((160, 90), Image.Resampling.BOX))
            writer.stdin.write(im.tobytes())
        writer.stdin.close()
        if writer.wait(timeout=200):
            raise ValueError("合成失败")
    probe(output, "工艺合辑", sum(n for _, n in ORDER), False)
    report.update(
        sha256=digest(output),
        frames=index + 1,
        rgb_mae=verify_composite(output, thumbnails),
    )
    save(dest / "review.json", report)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "clips", type=Path, nargs=4, help="整机、湿磨、拆检、通流的 master 子目录"
    )
    parser.add_argument("--photo", type=Path, required=True)
    parser.add_argument(
        "--font", dest="font_path", type=Path, required=True, help="PingFang.ttc"
    )
    parser.add_argument("--dest", type=Path, required=True)
    create(**vars(parser.parse_args(argv)))


if __name__ == "__main__":
    main()
