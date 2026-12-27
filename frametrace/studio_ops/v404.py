from .v400 import spec, field, require, source
import hashlib, wave
from .v403 import raw, save, expiry
from .v402 import line
from .. import media

SPEC = spec(
    "逐句原声替换",
    "从本版母带独立生成试听和复核片。补录不足时补静音，过长不截断。",
    field("mode", "声源", "采用补录", "select", options=["采用补录", "恢复原音"]),
    field("id", "句号", "S01-01", from_op="v403", from_key="data.id"),
    field("take", "听审通过的录音摘要", "", from_op="v403", from_key="data.sha256"),
    field("ok", "我已核对读法、声音和许可", False, "bool"),
)


def master(ctx):
    with wave.open(str(source(ctx, "narration.wav"))) as f:
        require(
            (f.getnchannels(), f.getsampwidth(), f.getframerate()) == (1, 2, 48000)
            and f.getnframes() == ctx.report["frames"] * 2000
            and f.getnframes() <= 48000 * 600,
            "操作仅支持 10 分钟内标准无损母带",
        )
        data = f.readframes(f.getnframes())
        require(len(data) == f.getnframes() * 2, "母带不完整")
        return data


def replace(original, row, take, meta):
    expiry(meta["until"])
    require(
        meta["key"] == row["key"]
        and hashlib.sha256(take).hexdigest() == meta["sha256"],
        "录音或原文已变化，须重新听审",
    )
    a, b = row["start"] * 4000, row["end"] * 4000
    require(
        len(take) <= b - a,
        f"超窗 {(len(take) - b + a) / 96000:.3f} 秒，请重新录音或延镜",
    )
    return original[:a] + take.ljust(b - a, b"\0") + original[b:]


def remux(ctx, path, name):
    movie = source(ctx)
    media._run(
        media.FF
        + [
            "-i",
            str(movie),
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(ctx.out / name),
        ]
    )


def run(ctx, d):
    row = line(ctx, d["id"])
    original = master(ctx)
    meta = None
    if d["mode"] == "采用补录":
        prior = ctx.latest("v403")
        require(prior and d["ok"] is True, "请先接收并复核本镜补录")
        meta = prior["data"]
        require(meta["sha256"] == d["take"], "录音已更新，请重新试听")
        pcm = replace(
            original, row, raw(ctx.file("v403", "take.wav").read_bytes()), meta
        )
    else:
        require(d["mode"] == "恢复原音", "未选择音源")
        pcm = original
    a, b = max(0, row["start"] - 24) * 4000, (row["end"] + 24) * 4000
    save(ctx.out / "context.wav", pcm[a:b])
    path = ctx.out / "master.wav"
    save(path, pcm)
    remux(ctx, path, "recut.mp4")
    return dict(
        summary=f"{row['id']} · {d['mode']} · {len(pcm) // 2} 样点",
        data=dict(
            id=row["id"],
            mode=d["mode"],
            until=meta["until"] if meta else None,
            take=meta["sha256"] if meta else None,
            before=hashlib.sha256(original).hexdigest(),
            after=hashlib.sha256(pcm).hexdigest(),
            movie=media._hash(ctx.out / "recut.mp4"),
        ),
    )
