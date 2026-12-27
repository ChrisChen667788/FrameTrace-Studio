from .n065 import *

SPEC = spec(
    "分章低码率审片代理",
    "将原片或已合成节目压制为 360p H.264 + AAC。保留原始时间码，并将章节写入视频容器。",
    option("mode", "片源", "项目原片", "曲线合成", "最新合版"),
    num("length", "每章最大秒数", 120, 5, 1800, step=1),
    text("expected", "片源指纹，留空读取最新", ""),
    kind="film",
)


def run(ctx, d):
    p, s, n, w, until = media_source(ctx, d["mode"])
    need(
        not d.get("expected") or d["expected"] == digest(p),
        "审片对象已更改，请重新加载",
    )
    step = whole(d["length"], 5, 1800) * 24
    marks = list(range(0, n, step))
    with tempfile.TemporaryDirectory(dir=ctx.out) as folder:
        meta = Path(folder) / "chapters.txt"
        meta.write_text(
            ";FFMETADATA1\n"
            + "".join(
                f"[CHAPTER]\nTIMEBASE=1/24\nSTART={x}\nEND={min(n, x + step)}\ntitle={i + 1:02d}\n"
                for i, x in enumerate(marks)
            )
        )
        output = ctx.out / "proxy.mp4"
        ff(
            "-i",
            p,
            "-i",
            meta,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-map_chapters",
            "1",
            "-vf",
            "scale=640:360",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-threads",
            2,
            "-crf",
            27,
            "-maxrate",
            "550k",
            "-bufsize",
            "1100k",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "64k",
            "-movflags",
            "+faststart",
            output,
        )
    verify(output, n, 640)
    chapters = json.loads(
        checked(
            ["ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(output)]
        )
    )["chapters"]
    need(
        [round(float(x["start_time"]) * 24) for x in chapters] == marks,
        "章节回读不一致",
    )
    shutil.copyfile(s, ctx.out / "proxy.srt")
    return result(
        f"360p · {n} 帧 · {len(marks)} 章",
        source=digest(p),
        until=until,
        sha256=digest(output),
        marks=marks,
        bytes=output.stat().st_size,
    )
