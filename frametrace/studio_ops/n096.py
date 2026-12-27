import tempfile, shutil, subprocess, sys, platform, hashlib, time
from pathlib import Path
from ..production import spec, num, text, need, result, dump
from .v500 import code, positive

SPEC = spec(
    "离线安装自检",
    "核对本地解释器、磁盘、FFmpeg 和 ffprobe，执行无网络依赖的短片编码、解码和帧计数。",
    text("operator", "操作者代号", "LOCAL"),
    num("reserve", "最低空闲 MiB", 512, 1, 100000000, step=1),
)


def run(ctx, d):
    actor = code(d["operator"])
    space = shutil.disk_usage(ctx.out).free // 2**20
    need(space >= positive(d["reserve"]), "磁盘余量不足，未开始写片")
    tools = {k: shutil.which(k) for k in ("ffmpeg", "ffprobe")}
    need(all(tools.values()), "媒体工具未安装")

    def cmd(k, *args):
        try:
            return subprocess.run(
                [tools[k], *args], capture_output=True, check=True, timeout=15
            ).stdout
        except (OSError, subprocess.SubprocessError) as e:
            raise ValueError(f"{k} 启动或自检失败") from e

    versions = {k: cmd(k, "-version").decode().splitlines()[0][:100] for k in tools}
    with tempfile.TemporaryDirectory(dir=ctx.out) as td:
        path = Path(td) / "test.mp4"
        start = time.monotonic()
        cmd(
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=25:duration=1",
            "-c:v",
            "libx264",
            str(path),
        )
        count = int(
            cmd(
                "ffprobe",
                "-v",
                "error",
                "-count_frames",
                "-show_entries",
                "stream=nb_read_frames",
                "-of",
                "csv=p=0",
                str(path),
            )
        )
        need(count == 25, "无法完整解码自检片")
        data = dict(
            operator=actor,
            free_mib=space,
            os=platform.system(),
            arch=platform.machine(),
            python=sys.version.split()[0],
            tools=versions,
            frames=count,
            ms=round((time.monotonic() - start) * 1000),
            digest=hashlib.sha256(path.read_bytes()).hexdigest(),
        )
    dump(ctx, "preflight.json", data)
    return result(
        f"编码解码 {count} 帧 · 空闲 {space} MiB",
        [dict(媒体工具=k, 版本=v) for k, v in versions.items()],
        ["自检不证明干净机器重装、真实项目复建或全系统零出站。"],
        **data,
    )
