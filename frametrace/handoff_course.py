"""Internal-only offline lessons, with independent instructor and learner sheets."""

import io
import json
import re
import zipfile
from html import escape as e

from . import media
from .handoff_io import sha
from .handoff_verify import MANIFEST

STYLE = """<style>body{max-width:960px;margin:36px auto;padding:0 18px;
font:16px/1.7 system-ui,sans-serif;color:#213339;background:#f5f6f4}
article,section{padding:20px;border:1px solid #d5dddd;border-radius:8px;background:white;margin:14px 0;break-inside:avoid;overflow-wrap:anywhere}
video{width:100%;max-height:56vh;background:#172425}button{font:inherit;text-align:left;color:#126659;
background:#e6f3f0;border-radius:6px;border:1px solid #b5d4cd;cursor:pointer;padding:7px 12px;margin:3px}
p{white-space:pre-wrap}small{color:#476965}h1{line-height:1.25}hr{border:0;border-bottom:1px solid #89949a;margin:36px 0 8px}</style>"""


def page(name, content):
    return (
        "<!doctype html><html lang='zh-CN'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        + "<title>"
        + e(name)
        + "</title>"
        + STYLE
        + "<body><h1>"
        + e(name)
        + "</h1>"
        + content
        + "</body></html>"
    ).encode("utf-8")


def lesson(project, report, root, *, caption_sha256=None):
    # Browser playback from local file URLs can restrict external subtitle tracks.
    # Present the burned-in captions plus portable sidecar for offline players.
    chapters = []
    script = []
    for s, row in zip(project.shots, report["shots"], strict=True):
        start = row["start_frame"] / report["fps"]
        label = e(f"{s.id} · {s.title}")
        chapters.append(
            f'<button data-start="{start:.9f}">{label} · {start:.2f} s</button>'
        )
        script.append(
            f"<article><b>{label}</b><p>{e(s.narration)}</p><details><summary>原句和出处</summary><p>{e(s.quote)}</p><small>{e(s.source)}</small></details></article>"
        )
    intro = "<small>内部复课 · 含原文摘录和送读稿，需单独核对授权</small><video controls preload='metadata' src='movie.mp4'></video><nav>"
    script_js = """<script>const movie=document.querySelector('video');
document.querySelectorAll('button').forEach(b=>b.onclick=()=>{
movie.currentTime=Number(b.dataset.start);movie.play().catch(()=>movie.controls=true)})</script>"""
    html = page(
        project.title,
        intro
        + "".join(chapters)
        + "</nav><h2>讲师提示</h2>"
        + "".join(script)
        + script_js,
    )
    source = (root / "captions.srt").read_bytes()
    if caption_sha256 is not None and sha(source) != caption_sha256:
        raise ValueError("字幕在打包期间发生变化")
    srt = source.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    if not srt.strip():
        raise ValueError("字幕无内容")
    if hasattr(media, "captions_vtt"):
        vtt = media.captions_vtt(srt)
    else:
        vtt = "WEBVTT\n\n" + re.sub(r"(\d\d:\d\d:\d\d),(\d{3})", r"\1.\2", srt)
    return {
        "index.html": html,
        "captions.vtt": vtt.encode("utf-8"),
        "movie.mp4": (root / "movie.mp4").read_bytes(),
    }


def archive(files):
    index = json.dumps({k: sha(v) for k, v in files.items()}, sort_keys=True).encode(
        "ascii"
    )
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as z:
        for name, data in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(name), data)
        z.writestr(zipfile.ZipInfo(MANIFEST), index)
    return output.getvalue(), sha(index)


def worksheet(audience, project, questions):
    if audience not in ("teacher", "student") or not questions:
        raise ValueError("请选择已有练习的讲师或学员版本")
    teacher = audience == "teacher"
    title = "讲师参考答案" if teacher else "学员练习"
    shots = {s.id: s for s in project.shots}
    sections = []
    for i, item in enumerate(questions, 1):
        s = shots[item["shot"]]
        head = f"<section><small>练习 {i:02} · {s.id}</small><p>{e(item['prompt'])}</p>"
        body = "<hr><hr>"
        if teacher:
            body = f"<p>参考答案 · {e(item['answer'])}</p><small>{e(s.source)} · {e(s.quote)}</small>"
        sections.append(head + body + "</section>")
    return page(title, "".join(sections))
