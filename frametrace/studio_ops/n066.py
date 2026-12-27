from .n065 import *
from PIL import Image, ImageDraw

SPEC = spec(
    "逐帧审片问题单",
    "对照原文填写应出现的关键术语或数值及单位。合并人工问题和机器检测，生成定位图。",
    grid("required", "字幕中应逐字出现的内容", []),
    grid("marks", "问题清单，每条含 frame、reason 及 note", []),
    text("expected", "片源指纹，留空读取最新", ""),
    kind="film",
)


def target(ctx):
    qa = latest(ctx, "n065")
    p, s, n, w, u = media_source(ctx, qa["mode"])
    need(qa["sha256"] == digest(p) and qa["captions"] == digest(s), "审片对象已变更")
    return qa, p, s


def merge(qa, lines, d):
    issues = qa["issues"].copy()
    for k in ("marks", "required"):
        need(type(d[k]) == list and len(d[k]) <= 100, "清单格式或长度不符")
    for t in d["required"]:
        term = expect(t, 72)
        if not any(term in s for _, _, s in lines):
            issues.append(dict(frame=0, reason="关键字缺失", note=term))
    for mark in d["marks"]:
        issues.append(
            dict(
                severity=expect(mark.get("severity", "需修"), 16),
                owner=expect(mark.get("owner", "导演"), 24),
                frame=whole(mark["frame"], 0, qa["frames"] - 1),
                reason=expect(mark["reason"], 42),
                note=expect(mark["note"], 180),
            )
        )
    return sorted(issues, key=lambda r: r["frame"])


def run(ctx, d):
    qa, p, s = target(ctx)
    need(
        not d.get("expected") or d["expected"] == digest(p),
        "审片对象已更改，请重新加载",
    )
    issues = merge(qa, cues(s.read_text(), qa["frames"]), d)
    points = sorted(
        {i["frame"] for i in issues} or {0, qa["frames"] // 2, qa["frames"] - 1}
    )[:12]
    with tempfile.TemporaryDirectory(dir=ctx.out) as t:
        strip = Image.new("RGB", (960, 204 * math.ceil(len(points) / 3)), "#0b1b27")
        draw = ImageDraw.Draw(strip)
        for i, f in enumerate(points):
            path = Path(t) / "p.png"
            ff(
                "-ss",
                f"{f / 24:.9f}",
                "-i",
                p,
                "-frames:v",
                1,
                "-vf",
                "scale=320:180",
                path,
            )
            x, y = i % 3 * 320, i // 3 * 204
            with Image.open(path) as im:
                strip.paste(im, (x, y))
            draw.text((x + 10, y + 183), f"F {f:06}  /  {clock(f)}", "#aceddc")
        strip.save(ctx.out / "review.png")
    dump(ctx, "issues.json", issues)
    return result(
        f"{len(issues)} 项待修",
        issues[:100],
        master=qa["sha256"],
        qa=fingerprint(qa),
        issues=issues,
        until=qa["until"],
        required=d["required"],
    )
