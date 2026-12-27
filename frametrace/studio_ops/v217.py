from .v200 import form, field, need
import io, hashlib
from PIL import Image, ImageOps

SPEC = form(
    "像素脱敏清样",
    "只接收可信单帧 JPG、PNG、WebP。按 EXIF 转正后以像素指定不透明矩形，左上含、右下不含。核对输出后再进入交付。",
    field(
        "photo", "原始样图", "file", None, required=True, accept=".png,.jpg,.jpeg,.webp"
    ),
    field("rects", "遮罩 [左,上,右,下] 像素", "json", [[10, 10, 180, 65]]),
    field("confirm", "已确认遮挡范围和本机处理权限", "bool", False),
)


def run(ctx, d):
    need(d["confirm"] is True, "请先核对遮罩和处理范围")
    need(d["photo"] and len(d["photo"]) <= 24_000_000, "请提供小于 24 MB 的样图")
    try:
        with Image.open(io.BytesIO(d["photo"]), formats=["JPEG", "PNG", "WEBP"]) as im:
            need(im.width * im.height <= 12_000_000 and getattr(im, "n_frames", 1) == 1)
            oriented = ImageOps.exif_transpose(im)
            rgb = Image.new("RGB", oriented.size, (255, 255, 255))
            rgba = oriented.convert("RGBA")
            rgb.paste(rgba, mask=rgba.getchannel("A"))
    except Exception as e:
        raise ValueError("请选取有效、单帧且不超过 1200 万像素的图片") from e
    rects = d["rects"]
    need(
        type(rects) == list and 1 <= len(rects) <= 100, "至少需要 1 处遮罩，最多 100 处"
    )
    color = (19, 29, 38)
    mask = Image.new("L", rgb.size, 0)
    for i, rect in enumerate(rects, 1):
        need(
            type(rect) == list and len(rect) == 4 and all(type(v) == int for v in rect),
            "遮罩需四个整数",
        )
        a, b, c, e = rect
        need(
            0 <= a < c <= rgb.width and 0 <= b < e <= rgb.height,
            f"第 {i} 处超出 {rgb.width} × {rgb.height} 像素",
        )
        mask.paste(255, tuple(rect))
    pixels = mask.histogram()[255]
    rgb.paste(color, (0, 0, *rgb.size), mask)
    path = ctx.out / "redacted.png"
    rgb.save(path, format="PNG")
    with Image.open(path) as check:
        need(
            not check.info and check.mode == "RGB" and check.tobytes() == rgb.tobytes(),
            "像素重读失败",
        )
    data = dict(
        width=rgb.width,
        height=rgb.height,
        masked=pixels,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        source_sha256=hashlib.sha256(d["photo"]).hexdigest(),
    )
    return dict(
        summary=f"{len(rects)} 处遮罩 · 重叠去重 {pixels:,} 像素",
        rows=[
            {
                "成图": f"{rgb.width} × {rgb.height}",
                "已遮盖": f"{100 * pixels / (rgb.width * rgb.height):.2f}%",
                "摘要": data["sha256"][:16],
            }
        ],
        data=data,
        warnings=["人工复看所有可见文字、倒影、设备信息。未自动识别其他敏感区域。"],
    )
