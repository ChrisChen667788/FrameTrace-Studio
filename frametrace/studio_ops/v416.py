from .v400 import spec, field, require, number, report, source, checked
from .. import media
from html import escape
import shutil, zipfile, json, subprocess

SPEC = spec(
    "离线插播播放器",
    "在指定主片帧前回顾一镜或插入已授权 24 fps H.264 短片。下载并解压 ZIP 后打开 index.html。",
    field("at", "插入帧", 48, "number", min=1, max=14399, step=1),
    field("index", "无上传时回顾第几镜", 1, "number", min=1, max=24, step=1),
    field("upload", "可选附片（MP4）", None, "file", accept=".mp4", required=False),
    field("rights", "上传时确认内部播放许可", False, "bool"),
)


def player(title, chapters, point):
    buttons = "".join(
        f'<button data-t="{number(n, 0, 14400)}">{escape(name)}</button>'
        for n, name in chapters
    )
    return (
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>镜证 · 内部课堂</title>
<style>body{background:#12171c;color:#ecf3f8;max-width:1080px;padding:5vw;margin:auto;font:16px/1.6 system-ui}h1{font-size:24px}video{width:100%;max-height:64vh;background:#0e1114}button{background:#243338;color:#a8eada;padding:10px 15px;border-radius:5px;border:none;margin:5px;cursor:pointer}p{color:#9acfc4}</style>
<h1>"""
        + escape(title)
        + """</h1><p id="status" role="status">内部复课 · 顺播插入一次，跳章跳过附片。</p>
<video id="base" src="movie.mp4" controls playsinline></video><video id="extra" src="extra.mp4" controls playsinline hidden></video>
<nav>"""
        + buttons
        + """<button id="skip" hidden>跳过附片</button></nav>
<script>
const main=document.querySelector('#base'),clip=document.querySelector('#extra'),skip=document.querySelector('#skip'),note=document.querySelector('#status');
const at="""
        + str(number(point, 1, 14399))
        + """/24;
let used=false,prev=0,missing=false;
function play(v){v.play().catch(()=>note.textContent='请点击播放继续')}
function back(t){clip.pause();clip.hidden=skip.hidden=true;main.hidden=false;main.currentTime=prev=t;note.textContent=missing?'附片不可用，仅播放主片。':'已回到主片';play(main)}
clip.onerror=()=>{missing=true;note.textContent='附片不可用，仅播放主片。';if(!clip.hidden)back(at)};
skip.onclick=clip.onended=()=>back(at);
main.onseeked=()=>prev=main.currentTime;
function tick(){
if(!main.seeking&&!main.hidden&&!main.paused){
const t=main.currentTime;
if(!used&&!missing&&prev<at&&t>=at){
used=true;main.pause();main.hidden=true;clip.hidden=skip.hidden=false;
note.textContent='正在播放附片 · 播放完成后继续主片';clip.currentTime=0;play(clip);
}
prev=t;
}
requestAnimationFrame(tick)}
requestAnimationFrame(tick);
for(const b of document.querySelectorAll('[data-t]'))b.onclick=()=>back(Number(b.dataset.t)/24);
</script></html>"""
    )


def inspect(path):
    try:
        data = json.loads(
            media._run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file",
                    "-f",
                    "mov",
                    "-show_streams",
                    "-of",
                    "json",
                    str(path),
                ],
                timeout=20,
            )
        )
        streams = data["streams"]
        v = next(x for x in streams if x["codec_type"] == "video")
        require(
            len(streams) <= 2
            and sum(x["codec_type"] == "video" for x in streams) == 1
            and v["codec_name"] == "h264"
            and v["avg_frame_rate"] == "24/1"
            and v["r_frame_rate"] == "24/1"
            and v["width"] * v["height"] <= 3840 * 2160
            and all(x["codec_name"] in ("aac", "h264") for x in streams),
            "附片需 24 fps H.264 MP4，音频仅 AAC，最大 4K",
        )
        return number(int(v["nb_frames"]), 1, 2880)
    except (RuntimeError, KeyError, StopIteration, subprocess.TimeoutExpired):
        raise ValueError("附片无有效视频流或无法读取") from None


def run(ctx, d):
    r = report(ctx)
    at = number(d["at"], 1, min(14399, r["frames"] - 1))
    movie = source(ctx)
    require(
        movie.stat().st_size <= 96 * 1024**2 and r["frames"] <= 14400,
        "播放器限 96 MiB、10 分钟以内主片",
    )
    path = ctx.out / "extra.mp4"
    if d["upload"] is not None:
        require(
            d["rights"] is True
            and isinstance(d["upload"], bytes)
            and len(d["upload"]) <= 24 * 1024**2,
            "请确认授权，上传限 24 MiB",
        )
        path.write_bytes(d["upload"])
    else:
        s = r["shots"][number(d["index"], 1, len(r["shots"])) - 1]
        shutil.copyfile(
            checked(ctx.root / "shots" / (s["id"] + ".mp4"), s["sha256"]), path
        )
    n = inspect(path)
    html = player(
        ctx.project.title,
        [
            (s["start_frame"], q.id + "　" + q.title)
            for q, s in zip(ctx.project.shots, r["shots"], strict=True)
        ],
        at,
    )
    (ctx.out / "index.html").write_text(html, encoding="utf8")
    with zipfile.ZipFile(ctx.out / "player.zip", "w") as z:
        z.write(movie, "movie.mp4")
        z.write(path, "extra.mp4")
        z.writestr("index.html", html)
    return dict(
        summary=f"主片 F{at} 前插入 {n} 帧",
        data=dict(at=at, extra=n, sha256=media._hash(path), source=r["sha256"]),
        warnings=["浏览器按播放时钟触发，非硬件逐帧同步。仅供内部审阅。"],
    )
