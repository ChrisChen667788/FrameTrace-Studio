from .n064 import *
from .v402 import cues
import array

SPEC = spec(
    "全片解码与音画检测",
    "完整解码视频与声音，按帧查近黑和整句静音。连续黑帧或声轨异常须回查。",
    option("mode", "片源", "项目原片", "最新合版", "曲线合成"),
    num("limit", "近黑阈值（帧）", 6, 1, 120, step=1),
    text("expected", "片源指纹，留空读取最新", ""),
    kind="film",
)


def media_source(ctx, mode):
    if mode == "项目原片":
        return (
            source(ctx),
            source(ctx, "captions.srt"),
            ctx.report["frames"],
            ctx.report["width"],
            None,
        )
    if mode == "曲线合成":
        from .x401 import plan as verify_timeline

        r = latest(ctx, "x401")
        verify_timeline(ctx, r["timeline"])
        if r.get("mix") and r["audio"] != "原声":
            track, _ = audio_path(ctx, r["audio"])
            need(digest(track) == r["mix"], "补录已改变，请先重新合成")
        return (
            ctx.file("x401", "program.mp4"),
            ctx.file("x401", "program.srt"),
            r["frames"],
            r["probe"]["width"],
            r["until"],
        )
    need(mode == "最新合版", "未知片源")
    s = latest(ctx, "n063")
    doc = active_plan(ctx)
    need(not s["original"] and s["plan"] == fingerprint(doc), "请重新合版")
    return (
        ctx.file("n063", "cut.mp4"),
        ctx.file("n063", "cut.srt"),
        doc["frames"],
        doc["width"],
        s["until"],
    )


def inspect_track(gray, pcm, lines, limit):
    n = len(gray)
    need(n and abs(len(pcm) - n * 1000) <= 2000, "音轨缺失或偏差超过两帧")
    issues = []
    for m in re.finditer(rb"[\x00-\x08]+", gray):
        if len(m[0]) >= limit:
            issues.append(dict(frame=m.start(), end=m.end(), reason="连续近黑"))
    for a, b, s in lines:
        part = pcm[a * 1000 : b * 1000]
        if max(map(abs, part), default=0) < 82:
            issues.append(dict(frame=a, end=b, reason="整句接近静音"))
    if not lines or not any(pcm):
        issues.append(dict(frame=0, end=n, reason="缺少台词或声音"))
    return issues


def metering(path):
    import subprocess

    probe = json.loads(
        checked(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name,sample_rate,channels,start_time,duration,avg_frame_rate",
                "-of",
                "json",
                str(path),
            ]
        )
    )["streams"]
    p = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-v",
            "info",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-af",
            "loudnorm=I=-23:TP=-1:LRA=7:print_format=json",
            "-f",
            "null",
            "-",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=180,
    )
    text = p.stderr.decode(errors="replace")
    need(p.returncode == 0 and "input_i" in text, "响度测量不可用")
    levels = json.loads(text[text.rindex("{") : text.rindex("}") + 1])
    packets = json.loads(
        checked(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_packets",
                "-show_entries",
                "packet=pts_time,duration_time",
                "-of",
                "json",
                str(path),
            ]
        )
    )["packets"]
    drift = []
    end = None
    for pkt in packets:
        at = float(pkt["pts_time"])
        if end is not None and abs(at - end) > 1 / 48000:
            drift.append(dict(at=at, gap=at - end))
        end = at + float(pkt["duration_time"])
    return dict(
        streams=probe,
        integrated_lufs=levels["input_i"],
        true_peak_dbtp=levels["input_tp"],
        lra_lu=levels["input_lra"],
        packets=len(packets),
        gaps=drift,
    )


def run(ctx, d):
    p, s, n, w, until = media_source(ctx, d["mode"])
    need(
        not d.get("expected") or d["expected"] == digest(p),
        "审片对象已更改，请重新加载",
    )
    need(n <= 24 * 3600, "请按一小时以内分卷审阅")
    verify(p, n, w)
    gray = ff(
        "-i",
        p,
        "-map",
        "0:v:0",
        "-vf",
        "scale=1:1:flags=area,format=gray",
        "-f",
        "rawvideo",
        "-",
    )
    need(len(gray) == n, "解码帧不全")
    pcm = array.array(
        "h", ff("-i", p, "-map", "0:a:0", "-ac", 1, "-ar", 24000, "-f", "s16le", "-")
    )
    issues = inspect_track(gray, pcm, cues(s.read_text(), n), whole(d["limit"], 1, 120))
    levels = metering(p)
    for gap in levels["gaps"]:
        issues.append(
            dict(
                frame=max(0, min(n - 1, round(gap["at"] * 24))),
                reason="音频时间戳不连续",
                note=str(gap["gap"]),
            )
        )
    doc = dict(
        metering=levels,
        sha256=digest(p),
        captions=digest(s),
        frames=n,
        issues=issues,
        until=until,
        mode=d["mode"],
        peak=max(map(abs, pcm), default=0),
        audio_samples_24k=len(pcm),
    )
    dump(ctx, "qa.json", doc)
    return result(
        f"完整回读 {n} 帧 · {levels['integrated_lufs']} LUFS · {levels['true_peak_dbtp']} dBTP · {len(issues)} 项异常",
        issues[:100],
        ["术语误读及局部遮挡必须另行听审和看图"],
        **doc,
    )
