import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

from .v300 import dump, number, spec, val
from .v302 import checked

SPEC = spec(
    "连续帧接触印样",
    "从最新动态棚拍成片精确解码首尾与中间帧。角落标注秒、帧及绝对帧号。",
    number("n", "抽取帧数", 9, 2, 24, True),
)


def indices(total, n):
    n = val(n, 2, 24, True)
    if n > total:
        raise ValueError("抽帧数不能超过总帧数")
    return [round(i * (total - 1) / (n - 1)) for i in range(n)]


def run(ctx, d):
    src = ctx.file("v302", "shot.mp4")
    ids = indices(len(ctx.latest("v302")["data"]["track"]), d["n"])
    sheet = Image.new("RGB", (1224, 260 * ((len(ids) + 2) // 3)), "#141c23")
    draw = ImageDraw.Draw(sheet)
    with tempfile.TemporaryDirectory(dir=ctx.out) as tmp:
        expression = (
            "select=" + "+".join(f"eq(n\\,{n})" for n in ids) + ",scale=400:225"
        )
        checked(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-i",
                str(src),
                "-vf",
                expression,
                "-fps_mode",
                "vfr",
                "-threads",
                "2",
                str(Path(tmp) / "%03d.png"),
            ]
        )
        for i, n in enumerate(ids):
            x, y = i % 3 * 408 + 4, i // 3 * 260 + 4
            with Image.open(Path(tmp) / f"{i + 1:03d}.png") as frame:
                sheet.paste(frame, (x, y))
            draw.text(
                (x + 4, y + 232),
                f"F {n:04d}    /    00:00:{n // 24:02d}:{n % 24:02d}",
                fill="#8be7d2",
            )
    sheet.save(ctx.out / "contact.jpg", quality=95)
    dump(ctx.out, "picked.json", ids)
    return dict(summary=f"已抽取 {len(ids)} 张审片样张", data=dict(frames=ids))
