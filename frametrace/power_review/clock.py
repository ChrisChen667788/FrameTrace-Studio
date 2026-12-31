"""Integer sample and frame clocks. All intervals are [start, end)."""

import json
from bisect import bisect_right
from fractions import Fraction
from math import ceil

from ..advisor import cases_power as legacy
from ..advisor.cases_core import digest, integer, items, need, ratio, rows, text, token
from .common import artifact, fields, pcm, sha256


def _line(value):
    label = text(value, 500)
    need("-->" not in label, "字幕含有时间标记")
    return label


def chapters(d):
    fields(d, "fps chapters", "separate")
    need(type(d.get("separate", False)) is bool, "分章开关无效")
    fps = ratio(d["fps"])
    need(1 <= fps <= 240, "帧率超出支持范围")
    result = []
    zh = []
    en = []
    files = []
    total = 0
    timings = []
    for key, c in rows(d["chapters"]).items():
        fields(c, "id samples rate cues", "voice append_to")
        samples = integer(c["samples"], 1, 10**10)
        rate = integer(c["rate"], 8000, 192000)
        if "voice" in c:
            audio, actual = pcm(c["voice"])
            need(actual == rate and len(audio) // 2 == samples, "语音采样点与声明不符")
        size = ceil(samples * fps / rate)
        offset = Fraction(total, 1) / fps
        prev = 0
        local = {"zh": [], "en": []}
        for cue in items(c["cues"]):
            fields(cue, "start end zh en", "words")
            a, b = integer(cue["start"]), integer(cue["end"])
            need(prev <= a < b <= samples, "字幕窗口重叠、越界或为空")
            prev = b
            words = []
            cursor = a
            for w in items(cue.get("words", []), empty=True):
                fields(w, "word start end")
                start, end = integer(w["start"]), integer(w["end"])
                need(cursor <= start < end <= b, "词时码须依次落在句窗内")
                cursor = end
                words.append(
                    {
                        "word": _line(w["word"]),
                        "samples": [start, end],
                        "frames": [
                            total + (start * fps // rate),
                            total + ceil(end * fps / rate),
                        ],
                    }
                )
            times = []
            for origin in (offset, Fraction(0)):
                x, y = [round((origin + Fraction(p, rate)) * 1000) for p in (a, b)]
                need(x < y, "字幕过短，毫秒量化后为空")
                times.append(f"{legacy._timestamp(x)} --> {legacy._timestamp(y)}")
            for lang, global_list in (("zh", zh), ("en", en)):
                line = _line(cue[lang])
                global_list.append(f"{len(global_list) + 1}\n{times[0]}\n{line}\n")
                local[lang].append(f"{len(local[lang]) + 1}\n{times[1]}\n{line}\n")
            timings.append(
                {
                    "chapter": key,
                    "samples": [a, b],
                    "frames": [total + a * fps // rate, total + ceil(b * fps / rate)],
                    "words": words,
                }
            )
        if d.get("separate"):
            for lang in ("zh", "en"):
                files.append(
                    artifact(
                        f"chapter-{len(result) + 1}-{lang}.srt",
                        "application/x-subrip",
                        "\n".join(local[lang]),
                    )
                )
        parent = c.get("append_to")
        if parent is not None:
            token(parent)
            need(
                any(ch["id"] == parent and not ch["append_to"] for ch in result),
                "附片须指向前面的正文章节",
            )
        result.append(
            {
                "id": key,
                "rate": rate,
                "samples": samples,
                "start_frame": total,
                "end_frame": total + size,
                "voice_end_s": str(offset + Fraction(samples, rate)),
                "tail_padding_s": str(size / fps - Fraction(samples, rate)),
                "append_to": parent,
                "source": digest(c),
            }
        )
        total += size
    if not d.get("separate"):
        files = [
            artifact(k + ".srt", "application/x-subrip", "\n".join(lines))
            for k, lines in (("zh", zh), ("en", en))
        ]
    return {
        "chapters": result,
        "frames": total,
        "fps": str(fps),
        "container_duration_s": str(total / fps),
        "timings": timings,
        "artifacts": files,
    }


def streams(d):
    fields(
        d,
        "video audio rate container_ms decoded_samples original_pcm joined_pcm fps chapters seeks",
        "wav_parts",
    )
    fps = ratio(d["fps"])
    need(1 <= fps <= 240, "不支持的帧率")
    for track in ("audio", "video"):
        fields(d[track], "timebase packets")
        for p in items(d[track]["packets"], 100000):
            fields(p, "pts duration")
    result = legacy.sync(d)
    if "wav_parts" in d:
        blocks = []
        for clip in items(d["wav_parts"], 100):
            samples, rate = pcm(clip)
            need(rate == d["rate"], "拼接采样率不一致")
            blocks.append(samples)
        need(
            sum(map(len, blocks)) // 2 == legacy._track(d["audio"])[0] * d["rate"],
            "分段样点总长与音频尾点不符",
        )
        need(sha256(b"".join(blocks)) == d["joined_pcm"], "分段样点与拼接摘要不符")
    issues = []
    if not result["pcm_identical"]:
        issues.append("原声与拼接样点不同")
    if any(result[k + "_discontinuities"] for k in ("video", "audio")):
        issues.append("流中存在断点")
    video = legacy._track(d["video"])[0]
    audio = legacy._track(d["audio"])[0]
    if video != audio:
        issues.append("音画尾点不齐")
    if Fraction(result["decoded_tail_samples"]) < 0:
        issues.append("解码样点不足")
    order = rows(d["chapters"])
    offsets = []
    frames = 0
    for ch in order.values():
        fields(ch, "id frames")
        offsets.append(frames)
        frames += integer(ch["frames"], 1)
    need(video == frames / fps, "章节与视频尾点不一致")
    seeks = []
    for frame in items(d["seeks"], 1000):
        n = integer(frame, 0, frames - 1)
        ch = bisect_right(offsets, n) - 1
        seeks.append(
            {
                "chapter": list(order)[ch],
                "offset": n - offsets[ch],
                "frame": n,
                "seconds": str(n / fps),
                "source_sample": round(n * d["rate"] / fps),
            }
        )
    # Numeric data only enters the static script. Local video files remain user
    # selected browser blobs. Seeked events are not proof of audible alignment.
    preview = _PLAYER.replace(
        "TARGETS", json.dumps([s["frame"] for s in seeks])
    ).replace("FRAME_RATE", json.dumps(float(fps)))
    return {
        **result,
        "issues": issues,
        "state": "review" if result["ok"] else "blocked",
        "drift_frames": str((audio - video) * fps),
        "seeks": seeks,
        "pcm_evidence": "分段样点已核" if "wav_parts" in d else "仅比对声明的摘要",
        "artifacts": [artifact("review.html", "text/html", preview)]
        if result["ok"]
        else [],
    }


_PLAYER = """<!doctype html><html lang="zh"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; media-src blob:">
<meta name="viewport" content="width=device-width">
<title>镜证 · 双路音画核查</title>
<style>body{font:16px system-ui;background:#142332;color:#ddedee;margin:3%}main{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr))}video{width:100%;display:block;margin:10px 0}button{padding:8px 12px;margin:4px;background:#b2eee3;border:none;color:#122634;border-radius:6px}pre{white-space:pre-wrap}</style>
<h1>逐帧远跳核查</h1><p>选择一版或两版同帧率的本地影片。核实文件身份后逐点检查。此页只记录浏览器定位耗时。</p>
<main><label>原片 <input type="file" accept="video/*"><video controls playsinline></video></label><label>混音版 <input type="file" accept="video/*"><video controls playsinline></video></label></main>
<button id="listen">切换监听至混音版</button><button id="both">同步播放</button><button id="pause">暂停</button><div id="points"></div>
<pre aria-live="polite" id="log"></pre><script>
const v=Array.from(document.querySelectorAll('video')),fps=FRAME_RATE,log=document.getElementById('log');
let active=0,epoch=0;
function pause(){v.forEach(x=>x.pause())}
function mute(){v.forEach((x,i)=>x.muted=i!==active)}
mute();
document.querySelectorAll('input').forEach((i,j)=>i.onchange=()=>{if(!i.files.length)return;pause();epoch++;URL.revokeObjectURL(v[j].src);v[j].src=URL.createObjectURL(i.files[0])});
document.getElementById('pause').onclick=pause;
document.getElementById('listen').onclick=e=>{active=1-active;mute();e.target.textContent='切换监听至'+(active?'原片':'混音版')};
document.getElementById('both').onclick=()=>{let selected=v.filter(x=>x.src);if(selected.length>1)selected[1].currentTime=selected[0].currentTime;selected.forEach(x=>x.play().catch(()=>log.textContent+='播放失败，请核实媒体。'))};
for(const n of TARGETS){
let b=document.createElement('button');b.textContent='帧 '+n;
b.onclick=()=>{pause();const s=performance.now(),seq=++epoch,paths=v.filter(x=>x.src);if(!paths.length||paths.some(x=>!Number.isFinite(x.duration)||n/fps>=x.duration)){log.textContent+='请检查本地片源与时长。';return}
let left=paths.length;
for(const x of paths){x.onseeked=()=>{x.onseeked=null;if(seq!==epoch)return;if(Math.abs(x.currentTime*fps-n)>1){log.textContent+='定位偏差超出一帧';return}
if(--left===0)log.textContent+='帧 '+n+' · '+paths.length+' 路 · '+(performance.now()-s).toFixed(1)+' ms\\n'};x.currentTime=n/fps}
};document.querySelector('#points').append(b)}
</script></html>"""
