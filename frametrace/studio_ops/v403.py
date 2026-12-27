from .v400 import spec, field, require, clean, dump
import io, wave, hashlib
from datetime import date
from .v402 import line

SPEC = spec(
    "授权录音接收",
    "仅本机内部补录。先在分句清单确认句号，上传 48 kHz 单声道 16 位 PCM WAV。",
    field("id", "句号", "S01-01"),
    field("actor", "配音人或授权编号", ""),
    field("until", "有效期至（含当日，YYYY-MM-DD）", ""),
    field("ok", "确认拥有内部使用许可", False, "bool"),
    field("wav", "录音", None, "file", accept=".wav", required=True),
)


def expiry(value):
    try:
        until = date.fromisoformat(clean(value, 10))
    except ValueError:
        raise ValueError("授权期限请使用 YYYY-MM-DD") from None
    require(until >= date.today(), "授权已过期")


def raw(data):
    require(
        isinstance(data, bytes) and 44 < len(data) <= 16 * 1024**2,
        "WAV 缺失或超过 16 MiB",
    )
    try:
        with wave.open(io.BytesIO(data)) as f:
            require(
                (f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getcomptype())
                == (1, 2, 48000, "NONE"),
                "请转为 48 kHz 单声道 16 位 PCM",
            )
            pcm = f.readframes(f.getnframes())
            require(
                len(pcm) == 2 * f.getnframes() and len(pcm) >= 4800 and any(pcm),
                "录音缺失、过短或静音",
            )
            return pcm
    except (EOFError, wave.Error):
        raise ValueError("无效 WAV") from None


def save(path, pcm):
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, 48000, len(pcm) // 2, "NONE", "NONE"))
        f.writeframes(pcm)


def run(ctx, d):
    require(d["ok"] is True, "需声明内部使用许可")
    expiry(d["until"])
    actor = clean(d["actor"], 60)
    row = line(ctx, d["id"])
    pcm = raw(d["wav"])
    save(ctx.out / "take.wav", pcm)
    n = len(pcm) // 2
    sig = hashlib.sha256(pcm).hexdigest()
    data = dict(
        id=row["id"],
        key=row["key"],
        samples=n,
        actor=actor,
        until=d["until"],
        sha256=sig,
    )
    dump(ctx, "take.json", data)
    delta = (n - row["samples"]) / 48000
    return dict(
        summary=f"{row['id']} · 候选录音 {n / 48000:.3f} 秒",
        rows=[
            {
                "录音人": actor,
                "有效期": d["until"],
                "窗口差（秒）": round(delta, 4),
                "音频指纹": sig[:12],
            }
        ],
        warnings=["超出原窗，请延镜并重新绑定或重新录音"] if delta > 0 else [],
        data=data,
    )
