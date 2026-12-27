from io import BytesIO

from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError

from .v300 import dump, file, number, spec, val


def picture(raw):
    if not raw:
        raise ValueError("缺少位图")
    try:
        with Image.open(BytesIO(raw), formats=["PNG", "JPEG"]) as im:
            if im.width * im.height > 8_500_000 or max(im.size) > 8192:
                raise ValueError("单图不能超过 850 万像素，长边不超过 8192")
            return ImageOps.exif_transpose(im).convert("RGB")
    except (OSError, Image.DecompressionBombError, UnidentifiedImageError) as e:
        raise ValueError("请使用完整的 PNG 或 JPEG") from e


def photo(k, label, required=True):
    return file(k, label, ".png,.jpg,.jpeg", required)


SPEC = spec(
    "影调曝光诊断",
    "按编码亮度统计暗部和高光，非线性测光。未上传时使用本版多角度棚拍的第一张。",
    photo("image", "棚拍图（可选）", False),
    number("floor", "暗部上界", 7, 0, 254, True),
    number("ceil", "亮部下界", 249, 1, 255, True),
    number("limit", "警示比例 %", 2, 0, 100),
)


def run(ctx, d):
    a = val(d["floor"], 0, 254, True)
    b = val(d["ceil"], 1, 255, True)
    if a >= b:
        raise ValueError("暗亮区间不能重叠")
    im = picture(d["image"] or ctx.file("v303", "view_0001.png").read_bytes())
    freq = im.convert("L").histogram()
    total = sum(freq)
    chart = Image.new("RGB", (824, 302), "#151d25")
    draw = ImageDraw.Draw(chart)
    for i, h in enumerate(freq):
        x = i * 3 + 28
        if h:
            draw.rectangle(
                [x, 270 - 218 * (h / max(freq)) ** 0.5, x + 2, 270],
                fill="#e68e66" if i <= a or i >= b else "#85d4c2",
            )
    draw.text((28, 14), "LUMA   /   0 - 255    /   SQRT COUNT", fill="#cde4e6")
    chart.save(ctx.out / "luma.png")
    dump(ctx.out, "bins.json", freq)
    dark = sum(freq[: a + 1]) * 100 / total
    bright = sum(freq[b:]) * 100 / total
    warnings = [
        k + "占比超限"
        for k, v in [("暗部", dark), ("高光", bright)]
        if v > val(d["limit"], 0, 100)
    ]
    return dict(
        summary=f"暗部 {dark:.2f}% · 亮部 {bright:.2f}%",
        data=dict(dark=dark, bright=bright),
        warnings=warnings,
    )
