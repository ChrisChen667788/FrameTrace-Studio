from PIL import Image, ImageChops, ImageDraw, ImageOps

from .v300 import choice, digest, dump, number, spec, val
from .v312 import photo, picture
from .v314 import diff

SPEC = spec(
    "候选同机位仲裁",
    "白色掩模保护区内不允许越过通道阈值。核对同机位与授权后手选一个候选，失败保留原片。比较图仅用于内部复核。",
    photo("base", "原片"),
    photo("mask", "白色保护区（可沿用上一份）", False),
    *(
        item
        for k in "ABC"
        for item in [
            photo(k, "候选 " + k, k == "A"),
            dict(
                key="ok" + k,
                label=f"{k} · 已确认机位和授权",
                type="bool",
                default=False,
            ),
        ]
    ),
    number("limit", "通道容差", 0, 0, 30, True),
    choice("take", "拟采用", "A", "B", "C", "原片"),
)


def run(ctx, d):
    origin = picture(d["base"])
    mask = (
        picture(d["mask"] or ctx.file("v315", "protect.png").read_bytes())
        .convert("L")
        .point(lambda x: 255 if x > 127 else 0)
    )
    if origin.size != mask.size or not mask.getbbox():
        raise ValueError("需要同尺寸且非空的掩模")
    board = Image.new("RGB", (980, 620), "#161e26")
    draw = ImageDraw.Draw(board)

    def thumbnail(pic, n, label):
        tile = ImageOps.contain(pic, (470, 265))
        x, y = n % 2 * 490 + 10, n // 2 * 310 + 9
        board.paste(tile, (x + (470 - tile.width) // 2, y + (265 - tile.height) // 2))
        draw.text((x + 8, y + 271), label, fill="#c9f9e6")

    thumbnail(origin, 0, "SOURCE")
    accepted = "原片"
    selected = origin
    rows = []
    for i, k in enumerate("ABC", 1):
        if not d.get(k):
            continue
        alt = picture(d[k])
        _, binary = diff(origin, alt, val(d["limit"], 0, 30, True))
        n = ImageChops.multiply(mask, binary).histogram()[255]
        valid = d["ok" + k] is True and n == 0
        if valid and d["take"] == k:
            accepted = k
            selected = alt
        thumbnail(alt, i, k + ("  ELIGIBLE" if valid else "  HOLD"))
        rows.append(
            {
                "候选": k,
                "保护区变化 px": n,
                "已确认": d["ok" + k],
                "准入": valid,
                "摘要": digest(d[k]),
            }
        )
    if not rows:
        raise ValueError("请至少提供一份候选")
    board.save(ctx.out / "board.jpg", quality=93)
    selected.save(ctx.out / "selected.png")
    data = dict(
        accepted=accepted,
        source=digest(d["base"]),
        mask=digest(mask.tobytes()),
        threshold=d["limit"],
        requested=d["take"],
        rows=rows,
        issued=False,
    )
    dump(ctx.out, "decision.json", data)
    return dict(
        summary="本次保留 · " + accepted,
        rows=rows,
        data=data,
        warnings=["未通过保护区与授权检查，保留原片"] if accepted != d["take"] else [],
    )
