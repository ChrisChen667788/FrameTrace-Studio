from .n045 import *
import csv
from xml.etree import ElementTree as ET

SPEC = spec(
    "剪辑交换与证据字幕",
    "导出含帧、样点、章号、原文键的剪辑决定表与离线四轨图。颜色区分对象、机位、原文和声音。",
    option("input", "时间线", "最新编辑", "原草剪"),
    num("width", "时间尺宽度", 1280, 640, 4000, step=1),
    kind="film",
)


def current(ctx, which):
    need(which in ("最新编辑", "原草剪"), "未知时间线")
    base = latest(ctx, "n045")
    if which == "最新编辑" and ctx.latest("n046"):
        r = latest(ctx, "n046")
        if r["document"]["base"] != base["sha256"]:
            r = base
    else:
        r = base
    need(fingerprint(r["document"]) == r["sha256"], "时间线已失效")
    return r["document"]


def timeline(doc, w):
    whole(w, 640, 4000)
    h = doc["cuts"][-1]["chapter"] * 180
    root = ET.Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        width=str(w),
        height=str(h),
        viewBox=f"0 0 {w} {h}",
    )
    ET.SubElement(root, "rect", width="100%", height="100%", fill="#111c24")
    for ch in range(1, h // 180 + 1):
        cuts = [c for c in doc["cuts"] if c["chapter"] == ch]
        scale = (w - 128) / (cuts[-1]["end"] - cuts[0]["start"])
        for lane, (title, f, color) in enumerate(
            [
                ("镜头", "id", "#7ccadd"),
                ("对象", "object", "#dfb374"),
                ("原文", "claim", "#a19cde"),
                ("旁白", "voices", "#8ad7b0"),
            ]
        ):
            y = (ch - 1) * 180 + 17 + lane * 36
            ET.SubElement(
                root, "text", x="14", y=str(y + 20), fill="#d6e6f2"
            ).text = f"{ch:02} · {title}"
            for c in cuts:
                x = 108 + (c["start"] - cuts[0]["start"]) * scale
                b = max(0.1, c["frames"] * scale - 2)
                rect = ET.SubElement(
                    root,
                    "rect",
                    x=str(x),
                    y=str(y),
                    width=str(b),
                    height="29",
                    rx="3",
                    fill=color,
                )
                ET.SubElement(
                    rect, "title"
                ).text = f"{c['id']} · {c[f]} · {c['frames']} 帧"
                if b >= 44:
                    ET.SubElement(
                        root,
                        "text",
                        x=str(x + 5),
                        y=str(y + 19),
                        fill="#111c24",
                        style="font:12px monospace",
                    ).text = c["id"][:4] if f == "id" else str(c[f])[:4]
    return ET.tostring(root, encoding="utf-8")


def run(ctx, d):
    doc = current(ctx, d["input"])
    (ctx.out / "tracks.svg").write_bytes(timeline(doc, d["width"]))
    md = [f"# {escape(doc['goal'])}"]
    with (ctx.out / "cut-list.csv").open("w", newline="", encoding="utf-8-sig") as f:
        wr = csv.writer(f)
        fields = [
            "chapter",
            "id",
            "source",
            "start",
            "end",
            "sample",
            "offset",
            "object",
            "claim",
            "voices",
            "locked",
            "locks",
            "program",
            "programSample",
            "keys",
            "ink",
            "transition",
            "handles",
        ]
        wr.writerow(fields)
        for c in doc["cuts"]:
            row = dict(program=c["start"], programSample=c["sample"]) | c
            wr.writerow([row.get(x, "") for x in fields])
            k = doc["claims"][c["claim"]]
            md.append(
                f"## {c['id']} · {c['start']}–{c['end'] - 1} 帧\n\n{escape(c['shot']['narration'])}\n\n> {escape(k['quote'])}\n\n{c['claim']} · {escape(k['source'])} · {k['scope']}"
            )
    index = []
    for c in doc["cuts"]:
        k = doc["claims"][c["claim"]]
        pg = re.search(r"(?:第\s*|[Pp]\.?\s*)([0-9]{1,5})(?:\s*页)?", k["source"])
        index.append(
            {
                "cut": c["id"],
                "page": int(pg[1]) if pg else None,
                "source": c["source"],
                "claim": c["claim"],
                "object": c["object"],
                "render": "frametrace/studio_ops/x401.py:render_segments",
                "signature": fingerprint(c),
            }
        )
    dump(ctx, "shot-index.json", index)
    (ctx.out / "script.md").write_text("\n\n".join(md))
    return result(f"{len(doc['cuts'])} 个剪辑决定 · 24 fps", timeline=fingerprint(doc))
