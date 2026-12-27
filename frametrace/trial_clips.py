"""Author-assisted, deterministic local candidates for docs/paired86.json. No provider calls."""

from functools import lru_cache
import argparse, subprocess as sp, json, math, tempfile, time
from pathlib import Path
from types import SimpleNamespace
from PIL import Image, ImageDraw, ImageFont
from .studio_ops import n025, x102
from .production import defaults, need, fingerprint
from .paired86 import hashfile, write

LINES = {
    "Mine": [
        "正对圆盘，先看静止的八块滤扇。",
        "这是题设示意图，尺寸没有经过实测。",
        "标出最上方的第一块，记住它的位置。",
        "从正面看，圆盘逆时针旋转四十五度。",
        "现在停住。第一块已经转到左上方。",
        "看上方的箭头，第二块接替了第一块。",
    ],
    "Heat": [
        "冷侧入口三十摄氏度，热负荷保持二十千瓦。",
        "先用热负荷除以热容流率，算出温升。",
        "流率为一千瓦每开尔文，温升二十开尔文。",
        "入口加上温升，出口为五十摄氏度。",
        "流率翻倍，温升降到十开尔文。",
        "再加上入口温度，出口降到四十摄氏度。",
    ],
    "Bank": [
        "请看虚构工单，编号为 Q 七。",
        "前一天晚上十一点五十八分，受理信息可见。",
        "第二天零点零一分，后台完成了处理。",
        "完成回执在零点零三分才到达。",
        "把时间拨回到零点零二分。",
        "只看当时可见的信息，能确认到哪一步？",
    ],
    "Guide": [
        "工单 Q 七，需要区分发生时间和获知时间。",
        "受理时，讲师已经看到了受理信息。",
        "虽然零点零一分，后台就已完成，",
        "但直到零点零三分，讲师才收到完成回执。",
        "所以零点零二分，只能确认已经受理。",
        "等到回执可见，才能确认已经完成。",
    ],
}
TITLES = {
    "Mine": "哪一块滤扇会到达顶部？",
    "Heat": "热容流率翻倍，出口温度怎么变？",
    "Bank": "在这一刻，能确认到哪一步？",
    "Guide": "完成处理，何时可以确认？",
}
INK = "#132D40"
MUTED = "#506778"
BLUE = "#006A73"
GOLD = "#C45020"
LINE = "#C5D3D5"
WHITE = "#FFFFFF"


def ramp(t):
    t = min(1, max(0, t))
    return t * t * (3 - 2 * t)


@lru_cache
def font(path, size):
    return ImageFont.truetype(path, size)


def temperatures():
    data = defaults(n025.SPEC)
    return [
        n025.compute(
            [dict(v, value=k) if v["id"] == "F" else v for v in data["variables"]],
            data["formula"],
        )["Cout"][0]
        for k in [1, 2]
    ]


def exercise(out):
    d = defaults(x102.SPEC)
    d["events"][0]["known"] = d["events"][0]["event"]
    d["events"][1].update(
        event="2026-02-01T00:01:00+08:00", known="2026-02-01T00:03:00+08:00"
    )
    d["scenes"][0]["cut"] = "2026-02-01T00:02:00+08:00"
    for name, role in [("Bank", "学员"), ("Guide", "讲师")]:
        x102.run(SimpleNamespace(out=out), dict(d, role=role))
        (out / "exercise.json").rename(out / (name + ".json"))


def frame(topic, n, path):
    t = n / 25
    i = int(t / 5)
    pic = Image.new("RGB", (1280, 720), "#F4F7F5")
    g = ImageDraw.Draw(pic)

    def label(x, y, s, size=26, c=INK, a="lm"):
        g.text((x, y), s, font=font(path, size), fill=c, anchor=a)

    def line(x, y, x2, y2, c=LINE, w=2):
        g.line((x, y, x2, y2), fill=c, width=w)

    def dot(x, y, r, c):
        g.ellipse((x - r, y - r, x + r, y + r), fill=c)

    labels = {
        "Mine": "结构观察    /    题设示意",
        "Heat": "能量平衡    /    两种工况",
        "Bank": "虚构工单    /    学员练习",
        "Guide": "虚构工单    /    讲师解答",
    }
    label(68, 57, labels[topic], 22, BLUE)
    label(68, 114, TITLES[topic], 41)
    label(1210, 65, f"{i + 1:02}    /    06", 23, MUTED, "rm")
    line(68, 161, 1210, 161)
    if topic == "Mine":
        x, y = 364, 385

        def polar(r, deg):
            return x + r * math.cos(math.radians(deg)), y + r * math.sin(
                math.radians(deg)
            )

        turn = 45 * ramp((t - 15.35) / 4.2)
        for k in range(8):
            deg = k * 45 - 90 - turn
            c = BLUE if k == 0 and i >= 2 else GOLD if k == 1 and i == 5 else "#DCE6E7"
            poly = [
                polar(r, deg + j * 0.7)
                for r, js in [(187, range(-31, 32)), (49, range(31, -32, -1))]
                for j in js
            ]
            g.polygon(poly, fill=c, outline=INK, width=2)
            if i >= 2:
                label(
                    *polar(132, deg),
                    str(k + 1),
                    28,
                    INK if c == "#DCE6E7" else WHITE,
                    "mm",
                )
        dot(x, y, 40, INK)
        dot(x, y, 22, "#F4F7F5")
        if i >= 2:
            tx, ty = polar(156, -90 if i == 5 else -90 - turn)
            c = GOLD if i == 5 else BLUE
            line(tx, ty, 575, 229, c, 3)
            line(575, 229, 640, 229, c, 3)
            angle = math.atan2(229 - ty, 575 - tx)
            head = [(tx, ty)] + [
                (tx + 20 * math.cos(angle + a), ty + 20 * math.sin(angle + a))
                for a in [-0.48, 0.48]
            ]
            g.polygon(head, fill=WHITE, outline=INK, width=2)
        label(
            680,
            249,
            ["正视图", "非实测", "第 1 块", "逆时针", "停止", "第 2 块"][i],
            34,
            BLUE,
        )
        label(
            680,
            363,
            ["8 块", "8 等分", "0°", f"{turn:.1f}°", "45°", "顶部"][i],
            72,
            INK,
        )
        label(
            680,
            482,
            [
                "以面对圆盘为准",
                "每份圆心角为 45°",
                "起始位置在正上方",
                "旋转一个分区",
                "第 1 块位于左上方",
                "第 2 块到达原位置",
            ][i],
            26,
            MUTED,
        )
    elif topic == "Heat":
        label(70, 204, "已知     Q = 20 kW      /      入口 30 °C", 26, MUTED)
        for k, out in enumerate(temperatures()):
            x = 70 + k * 585
            focus = k == int(i >= 4)
            g.rounded_rectangle(
                (x, 248, x + 553, 555),
                18,
                fill=WHITE,
                outline=BLUE if focus else LINE,
                width=3,
            )
            label(
                x + 31,
                296,
                f"工况 {'AB'[k]}      {k + 1} kW/K",
                27,
                BLUE if focus else MUTED,
            )
            dt = int(out - 30)
            if t >= (20 if k else 5):
                label(x + 31, 364, f"ΔT = 20 ÷ {k + 1} = {dt} K", 32)
                line(x + 31, 421, x + 505, 421, LINE, 12)
                ratio = ramp((t - (20 if k else 10)) / 2.2)
                if ratio:
                    line(x + 31, 421, x + 31 + 474 * dt / 20 * ratio, 421, GOLD, 12)
            if t >= (25 if k else 15):
                label(x + 31, 493, f"30 + {dt} = {int(out)} °C", 42, GOLD)
    else:
        teacher = topic == "Guide"
        label(70, 214, "Q7    /    事件与回执", 26, BLUE)
        marks = [
            (150, "23:58", "当晚受理"),
            (617, "00:01", "后台完成"),
            (927, "00:03", "收到回执"),
        ]
        line(100, 370, 1177, 370, LINE, 4)
        line(460, 285, 460, 466, LINE)
        label(460, 263, "次日", 21, MUTED, "mm")
        for j, (x, stamp, desc) in enumerate(marks):
            if i > j:
                dot(x, 370, 10, BLUE)
                label(x, 320, stamp, 30, INK, "mm")
                label(x, 422, desc, 24, MUTED, "mm")
        if i >= 4:
            x = round(927 - 155 * ramp((t - 20) / 1.25))
            if teacher and i == 5:
                x = round(772 + 155 * ramp((t - 25) / 0.8))
                dot(927, 370, 15, GOLD)
            line(x, 243, x, 284 if teacher and i == 5 else 465, GOLD, 4)
            if t >= 21.25:
                label(
                    x, 219, "00:03" if teacher and i == 5 else "00:02", 29, GOLD, "mm"
                )
        prompt = "按讲师当时能看到的信息判断"
        if teacher:
            prompt = [
                "先区分发生与获知",
                "收到受理信息",
                "完成回执仍在途中",
                "收到完成回执",
                "00:02   可确认受理",
                "00:03   可确认完成",
            ][i]
        label(640, 525, prompt, 33, INK, "mm")
    g.rounded_rectangle((66, 596, 1214, 677), 12, fill=INK)
    label(640, 635, LINES[topic][i], 30, WHITE, "mm")
    line(68, 694, 1210, 694, LINE, 3)
    line(68, 694, 68 + 1142 * n / 749, 694, BLUE, 3)
    return pic


def render(topic, out, path):
    from array import array

    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        track = bytearray()
        captions = []
        for i, s in enumerate(LINES[topic]):
            audio = tmp / f"{i}.aiff"
            sp.run(["say", "-v", "Tingting", "-r", "315", "-o", audio, s], check=True)
            samples = sp.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    audio,
                    "-ar",
                    "48000",
                    "-ac",
                    "1",
                    "-f",
                    "s16le",
                    "-",
                ]
            )
            need(
                len(samples) < 480000 and max(array("h", samples)) > 200,
                "旁白静音或超出五秒区间",
            )
            track.extend(samples.ljust(480000, b"\0"))
            captions.append(
                f"{i + 1}\n00:00:{5 * i:02},000 --> 00:00:{5 * i + 5:02},000\n{s}\n"
            )
        (out / (topic + ".srt")).write_text("\n".join(captions))
        (tmp / "voice.pcm").write_bytes(track)
        dest = out / (topic + ".mp4")
        with sp.Popen(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "rawvideo",
                "-pixel_format",
                "rgb24",
                "-s",
                "1280x720",
                "-r",
                "25",
                "-i",
                "pipe:0",
                "-f",
                "s16le",
                "-ar",
                "48000",
                "-ac",
                "1",
                "-i",
                tmp / "voice.pcm",
                "-c:v",
                "libx264",
                "-crf",
                "16",
                "-threads",
                "3",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-movflags",
                "+faststart",
                dest,
            ],
            stdin=sp.PIPE,
        ) as proc:
            for n in range(750):
                proc.stdin.write(frame(topic, n, path).tobytes())
            proc.stdin.close()
            need(proc.wait() == 0, "编码失败")
    sp.run(
        [
            "ffmpeg",
            "-nostdin",
            "-xerror",
            "-v",
            "error",
            "-i",
            dest,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ],
        check=True,
    )
    return json.loads(
        sp.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,nb_frames,duration",
                "-of",
                "json",
                dest,
            ]
        )
    )


def main():
    p = argparse.ArgumentParser(
        description="本机冻结题的人工辅助候选。需 macOS 中文语音与 FFmpeg"
    )
    p.add_argument("frozen", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("font")
    args = p.parse_args()
    plan = json.loads(args.frozen.read_bytes())
    need(
        fingerprint(plan["plan"])
        == plan["digest"]
        == "d8ab7b4f27610bd8c7ef39c9c92dd4da5ff2091fc04ffbacbc96bc8be75f99ac",
        "题目被修改",
    )
    out = args.out
    out.mkdir(mode=0o700)
    exercise(out)
    for topic in LINES:
        start = time.monotonic()
        probe = render(topic, out, args.font)
        check = dict(
            probe=probe,
            sha=hashfile(out / (topic + ".mp4")),
            render_seconds=round(time.monotonic() - start, 3),
            task=fingerprint(
                plan["plan"]["tests"]["Bank" if topic == "Guide" else topic]
            ),
            mode="人工编排的本机参考，费用、制作工时和外部评委待核",
            eligible=False,
        )
        write(out / (topic + "-check.json"), check)
        print(topic, check, flush=True)


if __name__ == "__main__":
    main()
