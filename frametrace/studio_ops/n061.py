"""Render edit-decision lists against the verified source movie, losslessly."""

from .n057 import *
from .n049 import edit
from .v302 import checked, verify
import shutil, tempfile

SPEC = spec(
    "增量渲染变更单",
    "以本版成片为底。对换序、镜头级曝光和渐隐转场逐镜计算指纹。切口不得截断一句旁白。",
    grid("grades", "镜头亮度增量，范围 -0.2 至 0.2", {}),
    num("fade", "相邻镜淡至黑再淡入，各侧帧数", 0, 0, 12, step=1),
    option("audio", "声音来源", "原声", "已定剪补录", "逐句选录"),
    kind="film",
)


def audio_path(ctx, mode):
    if mode == "原声":
        return source(ctx, "narration.wav"), None
    if mode == "逐句选录":
        chosen = latest(ctx, "x402")
        if chosen["until"]:
            expiry(chosen["until"])
        need(
            chosen["sheet"] == latest(ctx, "n057")["sha256"], "校音单已改变，请重做选录"
        )
        path = ctx.file("x402", "mix.wav")
        need(digest(path) == chosen["sha256"], "混音摘要不符")
        return path, chosen["until"]
    need(mode == "已定剪补录", "未知音轨")
    mix = latest(ctx, "n059")
    expiry(mix["until"])
    need(
        mix["batch"] == fingerprint(latest(ctx, "n058"))
        and mix["sheet"] == latest(ctx, "n057")["sha256"],
        "补录已变化",
    )
    return ctx.file("n059", "mix.wav"), mix["until"]


def graph(doc, report, params, lines):
    need(not doc["independent"], "独立讲义须先渲为影片")
    regions = {s["id"]: s for s in report["shots"]}
    need(
        not any(
            c.get("keys") or c.get("ink") or c.get("transition", {}).get("frames")
            for c in doc["cuts"]
        ),
        "含曲线、笔迹或跨镜转场，请用四轨时间线里的合成按钮",
    )
    grades = params["grades"]
    cuts = doc["cuts"]
    need(
        type(grades) == dict and set(grades) <= {c["id"] for c in cuts},
        "调色引用未知镜号",
    )
    fade = whole(params["fade"], 0, 12)
    nodes = []
    for i, c in enumerate(cuts):
        r = regions[c["source"]]
        a = r["start_frame"] + c["offset"]
        n = c["frames"]
        b = a + n
        need(b <= r["end_frame"] and 2 * fade < n, "超出原片或转场过长")
        need(
            not any(x["start"] < v < x["end"] for x in lines for v in (a, b)),
            "剪切点截断语音，请移至句间",
        )
        grade = real(grades.get(c["id"], 0), -0.2, 0.2)
        node = dict(
            id=c["id"],
            start=c["start"],
            frames=n,
            source=a,
            brightness=grade,
            fadeIn=fade if i else 0,
            fadeOut=fade if i + 1 < len(cuts) else 0,
        )
        node["signature"] = fingerprint(
            [
                "avc-lossless-v1",
                report["sha256"],
                a,
                n,
                grade,
                node["fadeIn"],
                node["fadeOut"],
            ]
        )
        nodes.append(node)
    return nodes


def plan(ctx, d):
    doc = edit(ctx)
    source(ctx)
    audio, until = audio_path(ctx, d["audio"])
    return dict(
        nodes=graph(doc, report(ctx), d, manifest(ctx)),
        audio=digest(audio),
        until=until,
        settings=d,
        frames=doc["frames"],
        width=ctx.report["width"],
        timeline=fingerprint(doc),
        engine=checked(["ffmpeg", "-version"]).splitlines()[0].decode(),
    )


def run(ctx, d):
    doc = plan(ctx, d)
    prior = (ctx.latest("n062") or {}).get("data", {})
    cache = prior.get("cache", {}) if prior.get("engine") == doc["engine"] else {}
    dump(ctx, "render-plan.json", doc)
    return result(
        f"{len(doc['nodes'])} 镜 · {doc['frames']} 帧",
        [
            {
                "镜号": n["id"],
                "画面": "待复核缓存" if n["signature"] in cache else "重建",
                "窗口": f"{n['start']} + {n['frames']}",
            }
            for n in doc["nodes"]
        ],
        plan=doc,
        sha256=fingerprint(doc),
        until=doc["until"],
    )
