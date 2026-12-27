from .n067 import *
from ..media import _font
import zipfile

SPEC = spec(
    "内审样片与签审包",
    "未签版烧录显眼内审标记。签审包核对视频、字幕、问题单和本次审片记录。",
    option("mode", "目的", "未审核样片", "内部签审包"),
    kind="film",
)


def accept(qa, ticket, issues):
    need(
        qa["sha256"] == ticket["master"]
        and fingerprint(issues) == ticket["review"]
        and fingerprint(qa) == issues["qa"]
        and not issues["issues"],
        "片源或审核记录变化，旧签审失效",
    )
    if ticket["until"]:
        expiry(ticket["until"])


def run(ctx, d):
    qa, p, s = target(ctx)
    if d["mode"] == "未审核样片":
        label = Image.new("RGB", (236, 48), "#a13723")
        ImageDraw.Draw(label).text(
            (12, 24), "内审样片   /   未审核", "#fff", _font(21, True), anchor="lm"
        )
        with tempfile.TemporaryDirectory(dir=ctx.out) as t:
            logo = Path(t) / "label.png"
            label.save(logo)
            ff(
                "-i",
                p,
                "-i",
                logo,
                "-filter_complex",
                "[0:v][1:v]overlay=W-w-22:24:repeatlast=1",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-threads",
                4,
                "-c:a",
                "copy",
                ctx.out / "draft.mp4",
            )
        verify(ctx.out / "draft.mp4", qa["frames"], media_source(ctx, qa["mode"])[3])
        return result("水印样片已生成", until=qa["until"], approved=False)
    ticket = latest(ctx, "n067")
    issues = latest(ctx, "n066")
    accept(qa, ticket, issues)
    files = {
        "master.mp4": p,
        "captions.srt": s,
        "qa.json": ctx.file("n065", "qa.json"),
        "issues.json": ctx.file("n066", "issues.json"),
        "attestation.json": ctx.file("n067", "attestation.json"),
    }
    path = ctx.out / "internal.zip"
    with zipfile.ZipFile(path, "w") as z:
        for k, f in files.items():
            z.write(f, k)
        z.writestr("manifest.json", compact({k: digest(v) for k, v in files.items()}))
    return result(
        "内部签审包已生成", sha256=digest(path), until=qa["until"], external=False
    )
