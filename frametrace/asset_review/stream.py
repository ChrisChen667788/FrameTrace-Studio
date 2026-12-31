"""Frame-at-a-time lossless compositor. No uncompressed clips on disk."""

import hashlib
import subprocess
from contextlib import contextmanager
from threading import Timer

from PIL import Image

from ..production import need

MAX_FILE = 40_000_000


@contextmanager
def pipe(command, *, write=False):
    stream = subprocess.PIPE
    null = subprocess.DEVNULL
    try:
        p = subprocess.Popen(
            ["ffmpeg", "-nostdin", "-v", "error", "-xerror", *command],
            stdin=stream if write else null,
            stdout=null if write else stream,
            stderr=null,
        )
    except OSError as exc:
        raise ValueError("FFmpeg 未就绪") from exc
    timer = Timer(240, p.kill)
    timer.daemon = True
    timer.start()
    try:
        with p.stdin if write else p.stdout as fp:
            yield fp
        need(p.wait(timeout=10) == 0, "视频流不完整、超出处理时限或格式错误")
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("流处理超时或输出已中断") from exc
    finally:
        timer.cancel()
        if p.poll() is None:
            p.kill()
            p.wait()


def reader(path, n):
    return pipe(
        [
            "-threads",
            "2",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-noautorotate",
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-an",
            "-frames:v",
            str(n + 1),
            "-fps_mode",
            "passthrough",
            "-pix_fmt",
            "rgb24",
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "pipe:1",
        ]
    )


def encode(path, w, h, n, fps):
    return pipe(
        [
            "-f",
            "rawvideo",
            "-pixel_format",
            "rgb24",
            "-video_size",
            f"{w}x{h}",
            "-framerate",
            str(fps),
            "-i",
            "pipe:0",
            "-c:v",
            "libx264rgb",
            "-qp",
            "0",
            "-preset",
            "ultrafast",
            "-threads",
            "2",
            "-an",
            "-fs",
            str(MAX_FILE),
            "-n",
            str(path),
        ],
        write=True,
    )


def frame(fp, size):
    buf = fp.read(size)
    need(len(buf) == size, "解码提前结束，已停止合成")
    return buf


def combine(src, cand, target, mask, tracked, metadata, probe):
    w, h, n, fps = metadata
    size = w * h * 3
    changed = 0
    expected = []
    with reader(src, n) as a, reader(cand, n) as b, encode(target, w, h, n, fps) as c:
        for i in range(n):
            x, y = frame(a, size), frame(b, size)
            if i in (0, n - 1):
                z = x
            else:
                base = Image.frombytes("RGB", mask.size, y)
                base.paste(Image.frombytes("RGB", mask.size, x), mask=tracked(mask, i))
                z = base.tobytes()
                del base
            changed += z != x
            expected.append(hashlib.sha256(z).digest())
            c.write(z)
            del x, y, z
        need(not a.read(1) and not b.read(1), "输入包含未登记帧")
    need(changed, "候选未改变环境")
    need(
        target.stat().st_size < MAX_FILE and probe(target) == metadata,
        "输出超限或时间轴变化",
    )
    # Verify every decoded frame and independently restore protected regions
    # from the source. The restored frame must still be byte-identical.
    with reader(src, n) as a, reader(target, n) as c:
        for i, digest in enumerate(expected):
            x, z = frame(a, size), frame(c, size)
            need(hashlib.sha256(z).digest() == digest, f"第 {i} 帧无损回读不一致")
            if i in (0, n - 1):
                need(x == z, "交接帧变化")
            else:
                restored = Image.frombytes("RGB", mask.size, z)
                restored.paste(
                    Image.frombytes("RGB", mask.size, x), mask=tracked(mask, i)
                )
                need(restored.tobytes() == z, f"第 {i} 帧锁区像素变化")
                del restored
            del x, z
        need(not a.read(1) and not c.read(1), "输出帧数与时间轴不符")
    return changed, hashlib.sha256(b"".join(expected)).hexdigest()
