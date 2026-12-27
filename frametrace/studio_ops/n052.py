from .n051 import *
from .v302 import video
import zipfile, tempfile

SPEC = spec(
    "透明动效序列",
    "生成带透明通道的无损 PNG 序列及 H.264 审片，动效 JSON 保留镜内帧和全局偏移。",
    num("frames", "截取开头帧数（0 为整镜）", 0, 0, 288, step=1),
    kind="film",
)


def run(ctx, d):
    o = active(ctx)
    qa = latest(ctx, "n051")
    need(qa["ready"] and qa["key"] == fingerprint(o), "请先消除版面冲突并重新检查")
    n = whole(d["frames"] or o["frames"], 1, min(o["frames"], 288))
    with (
        tempfile.TemporaryDirectory(dir=ctx.out) as t,
        zipfile.ZipFile(ctx.out / "rgba.zip", "w") as z,
    ):
        z.writestr("overlay.json", compact(o))
        for i in range(n):
            p = Path(t) / f"view_{i + 1:04}.png"
            frame = draw(o, i)
            frame.save(p)
            z.write(p, f"{o['offset'] + i:06}.png")
            bg = Image.new("RGB", frame.size, "#243849")
            bg.paste(frame, (0, 0), frame)
            bg.save(p)
        video(Path(t), ctx.out / "motion.mp4", n, 1280)
    return result(
        f"透明图层 · {n} 帧 · 24 fps", frames=n, sha256=digest(ctx.out / "rgba.zip")
    )
