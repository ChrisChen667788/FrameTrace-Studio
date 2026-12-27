from .v200 import form, field, need, dump
from .v214 import parameters, draw, frame

SPEC = form(
    "外观三联审样",
    "锁定同一组刻度、铭牌与指针。生成两套表圈、以指尖为中心的微距和三联对照。",
    *parameters(True),
    field("plate", "铭牌", "text", "FT  ·  TEST"),
)


def run(ctx, d):
    a, one = draw(d, "A", "钛银")
    b, two = draw(d, "B", "石墨")
    _, macro = draw(d, "C", "石墨")
    need(a["core_sha256"] == b["core_sha256"], "尺线、铭牌或指针发生漂移")
    x, y = a["tip"]
    v = f"{x - 100} {y - 100} 200 200"
    for f, t, w in [
        ("titanium", one, "0 0 800 800"),
        ("graphite", two, "0 0 800 800"),
        ("macro", macro, v),
    ]:
        (ctx.out / (f + ".svg")).write_text(frame(t, w))
    out = '<svg xmlns="http://www.w3.org/2000/svg" width="1560" height="604" viewBox="0 0 1560 604"><rect width="1560" height="604" fill="#101920"/>'
    for i, (title, part, view) in enumerate(
        [
            ("01  /  TITANIUM", one, "0 0 800 800"),
            ("02  /  GRAPHITE", two, "0 0 800 800"),
            ("03  /  POINTER  ·  4×", macro, v),
        ]
    ):
        ox = 26 + 520 * i
        out += f'<text x="{ox}" y="50" font-size="20" fill="#a7e2d8" font-family="system-ui">{title}</text><svg x="{ox}" y="78" width="468" height="468" overflow="hidden" viewBox="{view}">{part}</svg>'
    (ctx.out / "compare.svg").write_text(out + "</svg>")
    dump(ctx, "lock.json", a)
    return dict(
        summary="两套表圈 · 同源矢量表芯 · 指尖四倍微距",
        data=a,
        rows=[
            {
                "角度": a["angle_deg"],
                "读数": a["value"],
                "表芯指纹": a["core_sha256"][:16],
            }
        ],
        warnings=["材质为矢量外观示意。导出微距文件仍含完整矢量源，仅限内部核对。"],
    )
