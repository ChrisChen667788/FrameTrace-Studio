import shutil
import tempfile
import zipfile
from pathlib import Path

from .v300 import digest, dump, get, spec
from .v302 import checked, verify
from .v318 import current

SPEC = spec(
    "合成与交接归档",
    "使用本版动态棚拍和同轨词帧生成无声交接片。内部包包含相机和标记，不含源图、密钥或原始工程。",
    dict(key="overlay", label="叠加最新词帧序列", type="bool", default=True),
)


def combine(src, layers, dest, count):
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        with zipfile.ZipFile(layers) as z:
            expected = [f"cue_{i:04d}.png" for i in range(count)]
            if z.namelist() != expected:
                raise ValueError("透明图层存在缺帧或序号不一致")
            for name in expected:
                (Path(tmp) / name).write_bytes(z.read(name))
        checked(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-nostdin",
                "-y",
                "-i",
                str(src),
                "-framerate",
                "24",
                "-start_number",
                "0",
                "-i",
                str(Path(tmp) / "cue_%04d.png"),
                "-filter_complex",
                "[0:v][1:v]overlay=shortest=1:format=auto,format=yuv420p",
                "-threads",
                "4",
                "-c:v",
                "libx264",
                "-crf",
                "15",
                "-an",
                "-movflags",
                "+faststart",
                str(dest),
            ]
        )


def run(ctx, d):
    src = ctx.file("v302", "shot.mp4")
    r = ctx.latest("v302")["data"]
    frames = get(ctx)["track"]
    if (
        r["track"] != frames
        or not ctx.report
        or ctx.report["sha256"].get("model.glb") != r["mesh_sha256"]
        or digest(src.read_bytes()) != r["sha256"]
    ):
        raise ValueError("模型或轨道已改变，请重新拍摄")
    width = r["video"]["width"]
    count = len(frames)
    result = ctx.out / "review.mp4"
    memo = dict(
        unit="mm",
        fps=24,
        sensor=36,
        track=frames,
        mesh=r["mesh_sha256"],
        review_only=True,
        finish=r["finish"],
        power=r["power"],
        key=r["key"],
        rough=r["rough"],
    )
    if d["overlay"]:
        layers = ctx.file("v318", "layers.zip")
        c = ctx.latest("v318")["data"]
        if (
            c["track"] != frames
            or c["width"] != width
            or current(ctx) != c["style"]
            or digest(layers.read_bytes()) != c["layers_sha256"]
        ):
            raise ValueError("图层的轨迹、画幅或母版与当前版本不符，请重制")
        combine(src, layers, result, count)
        memo.update(cues=c["cues"], style=c["style"])
    else:
        shutil.copyfile(src, result)
    info = verify(result, count, width)
    dump(ctx.out, "camera.json", memo)
    files = ["review.mp4", "camera.json"]
    hashes = {n: digest((ctx.out / n).read_bytes()) for n in files}
    dump(ctx.out, "hashes.json", hashes)
    with zipfile.ZipFile(
        ctx.out / "review.zip", "w", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for f in files + ["hashes.json"]:
            z.write(ctx.out / f, f)
    with zipfile.ZipFile(ctx.out / "review.zip") as z:
        if any(digest(z.read(n)) != h for n, h in hashes.items()):
            raise ValueError("复核包校验未通过")
    return dict(
        summary=f"{count} 帧已回读 · 内部交接包已复核",
        data=dict(video=info, files=hashes),
    )
