from ..production import *

from .n017 import sha, slug
from .n021 import lines
from .. import cad
from io import BytesIO
import tempfile, subprocess, shutil

DEMO = (
    "sheet=FT101\nrev=A\nprojection=first\nscale=1:2\nhole_type=through\n"
    + "\n".join(
        f"{k}={v}" + ("±0.1" if k not in ("kind", "unit", "hole_count") else "")
        for k, v in cad.defaults().items()
    )
)
SPEC = spec(
    "图纸接收与纠偏",
    "每行一项 key=value，支持多视图重复标注。扫描件使用本机 Vision，候选不能自动签认。",
    upload("file", "标注清单、文字 PDF 或扫描页", ".pdf,.txt,.png,.jpg", False),
    area("body", "手工标注", DEMO),
    num("rotation", "逆时针纠偏 °", 0, -12, 12, step=0.1),
    num("contrast", "局部对比", 1, 0.5, 3, step=0.1),
)
VISION = """
import Foundation
import Vision
let r = VNRecognizeTextRequest()
r.recognitionLevel = .accurate
r.usesLanguageCorrection = false
try VNImageRequestHandler(url: URL(fileURLWithPath: CommandLine.arguments[1]), options: [:]).perform([r])
var out = [[String:Any]]()
for x in r.results ?? [] {
 if let y = x.topCandidates(1).first {
 let b = x.boundingBox
 out.append(["value":y.string,"confidence":Double(y.confidence),"box":[b.minX,1-b.maxY,b.maxX,1-b.minY]])
 }
}
print(String(data:try JSONSerialization.data(withJSONObject:out),encoding:.utf8)!)
"""


def scan(ctx, raw, d):
    from PIL import Image, ImageEnhance, ImageOps, ImageFilter

    with Image.open(BytesIO(raw)) as im:
        need(
            im.format in ("PNG", "JPEG") and im.width * im.height <= 15000000,
            "请选择 1500 万像素以内图像",
        )
        src = (
            ImageOps.exif_transpose(im)
            .convert("L")
            .rotate(
                real(d["rotation"], -12, 12),
                Image.Resampling.BICUBIC,
                expand=True,
                fillcolor=255,
            )
        )
        src = (
            ImageEnhance.Contrast(src)
            .enhance(real(d["contrast"], 0.5, 3))
            .filter(ImageFilter.UnsharpMask())
        )
        img = ctx.out / "corrected.png"
        src.save(img)
    if not shutil.which("swift"):
        return []
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "read.swift"
        p.write_text(VISION)
        proc = subprocess.run(
            ["swift", str(p), str(img)], capture_output=True, timeout=80
        )
        if proc.returncode:
            return []
        return [
            dict(page=1, line=i, **a) for i, a in enumerate(json.loads(proc.stdout), 1)
        ]


def run(ctx, d):
    raw = d["file"] or expect(d["body"], 50000).encode()
    need(len(raw) <= 12582912, "单图过大")
    optical = raw.startswith((b"\x89PNG", b"\xff\xd8"))
    ext = (
        "pdf"
        if raw.startswith(b"%PDF")
        else "png"
        if raw.startswith(b"\x89PNG")
        else "jpg"
        if optical
        else "txt"
    )
    (ctx.out / ("original." + ext)).write_bytes(raw)
    blanks = []
    if optical:
        obs = scan(ctx, raw, d)
        if not obs:
            blanks = [1]
    else:
        obs = []
        for page, ls in lines(raw):
            if not any(words for i, words in ls):
                blanks.append(page)
            for i, words in ls:
                if words:
                    obs.append(
                        dict(
                            page=page,
                            line=i,
                            value="".join(x[0] for x in words),
                            box=[x[1] for x in words if x[1]],
                            confidence=None,
                        )
                    )
    need(
        len(obs) <= 300 and sum(len(x["value"]) for x in obs) <= 18000,
        "请按单张图纸拆分",
    )
    headers = {}
    for a in obs:
        k, sep, v = a["value"].replace(" ", "").partition("=")
        if (
            k.lower()
            in ("sheet", "rev", "projection", "scale", "unit", "kind", "hole_type")
            and sep
        ):
            headers.setdefault(k.lower(), []).append(v)
    issues = [
        k
        for k in ("sheet", "rev", "projection", "scale", "unit", "kind", "hole_type")
        if len(set(headers.get(k, []))) != 1
    ]
    meta = {k: v[0] for k, v in headers.items()}
    for k, pattern in dict(
        sheet=r"[\w.-]{1,60}",
        rev=r"[\w.-]{1,30}",
        projection="first|third",
        scale="[1-9][0-9]*:[1-9][0-9]*",
        unit="mm",
        kind="flange|panel|sleeve|rail",
        hole_type="through",
    ).items():
        if k not in issues and not re.fullmatch(pattern, meta[k]):
            issues.append(k)
    if blanks:
        issues.append("空白或未识别页")
    out = dict(
        raw=sha(raw),
        meta=meta,
        issues=issues,
        observations=obs,
        engine="vision-1" if optical else "lines-1",
        coordinates="normalized top-left corrected" if optical else "pt or none",
    )
    out["id"] = fingerprint(out)
    dump(ctx, "sheet.json", out)
    return result(
        f"{len(obs)} 处标注 · 标题栏待核 {len(issues)} 项",
        [dict(字段=k, 原文=v) for k, v in meta.items()],
        issues,
        **out,
    )
