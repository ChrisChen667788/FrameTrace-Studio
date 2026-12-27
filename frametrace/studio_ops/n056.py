from .n055 import *
from ..media import _font
import io

SPEC = spec(
    "动态标注与双联审片",
    "逐帧投影目标点，在本地棚拍画面叠加引线、对象编号及帧号。附原始画面对照。",
    text("caption", "图注", "安装孔"),
    num("a", "标注入帧（相对拍摄段）", 0, 0, 143, step=1),
    kind="cad",
)


def paint(im, uv, label, n):
    w, h = im.size
    x, y = [round(v * s) for v, s in zip(uv, (w, h))]
    need(0 < x < w and 0 < y < h, "跟踪点出界")
    p = ImageDraw.Draw(im)
    col = "#75ffdd"
    r = w // 80
    font = _font(w // 50, True)
    width = round(font.getlength(label)) + 24
    left = w - width - 24 if x < w // 2 else 24
    py = 28 if y >= h / 2 else h - 70
    p.ellipse((x - r, y - r, x + r, y + r), outline=col, width=2)
    p.line([(x, y), (left + width // 2, py + 20)], fill=col, width=2)
    p.rounded_rectangle((left, py, left + width, py + 40), 5, "#081721", col)
    p.text((left + 12, py + 20), label, col, font, anchor="lm")
    p.text((w - 21, 10), f"F {n:04}", "#fff", anchor="rt")
    return im


def run(ctx, d):
    data = latest(ctx, "n055")
    check = latest(ctx, "n054")
    need(
        data["trace"] == fingerprint(check)
        and check["rig"] == latest(ctx, "n053")["sha256"],
        "拍摄与讲解点不匹配",
    )
    label = expect(d["caption"], 12) + f"  /  {check['feature']:02}"
    uv = {r["frame"]: r["uv"] for r in check["trace"]}
    w, n = data["width"], data["count"]
    a = whole(d["a"], 0, n - 1)
    with tempfile.TemporaryDirectory(dir=ctx.out) as t:
        folder = Path(t)
        v302.checked(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(ctx.file("n055", "shot.mp4")),
                str(folder / "view_%04d.png"),
            ]
        )
        for i in range(a, n):
            path = folder / f"view_{i + 1:04}.png"
            img = Image.open(path).convert("RGB")
            j = data["start"] + i
            marked = paint(img.copy(), uv[j], label, j)
            if i == (a + n) // 2:
                pair = Image.new("RGB", (2 * w, img.height))
                pair.paste(img)
                pair.paste(marked, (w, 0))
                pair.save(ctx.out / "compare.jpg", quality=93)
            marked.save(path)
        v302.video(folder, ctx.out / "tracked.mp4", n, w)
    return result(
        f"跟踪标注 · {n - a} 帧",
        sha256=digest(ctx.out / "tracked.mp4"),
        source=data["sha256"],
    )
