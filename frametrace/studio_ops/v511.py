from ..production import *
from decimal import Decimal
from .. import cad

SPEC = spec(
    "口述尺寸消歧",
    "限制一次一项，支持毫米、厘米、英寸。先显示新旧值，再由你决定是否带入草稿。",
    text("line", "文字指令", "厚度改为 1.8 厘米"),
    kind="cad",
)
MAP = {
    "thickness": "厚度|thickness",
    "hole_diameter": "安装孔直径|hole diameter",
    "outer_diameter": "外径|outer diameter",
    "bore_diameter": "内径|中心孔直径|bore",
    "width": "板宽|width",
    "height": "板高|height",
}


def run(ctx, d):
    s = expect(d["line"]).lower().strip()
    need(
        not re.search(
            r"否|不|别|勿|停|取消|[+−-]|\b(no|stop|cancel|not|never|don['’]?t)\b", s
        ),
        "操作已取消或含负值",
    )
    opts = [k for k, pat in MAP.items() if re.search(pat, s)]
    need(len(opts) == 1 and opts[0] in ctx.project.params, "参数不唯一或不适合本项目")
    k = opts[0]
    parts = re.findall(
        r"(?<![\d.])(\d+(?:\.\d+)?)\s*(毫米|厘米|英寸|mm|cm|inch(?:es)?\b|in\b)", s
    )
    need(
        len(parts) == len(re.findall(r"\d+(?:\.\d+)?", s)) == 1,
        "请只保留一个数值并注明单位",
    )
    v, unit = parts[0]
    x = Decimal(v) * Decimal(
        "25.4"
        if unit in ("英寸", "inch", "inches", "in")
        else "10"
        if unit in ("厘米", "cm")
        else "1"
    )
    need(
        x > 0 and x < 5001 and x.normalize().as_tuple().exponent >= -3,
        "毫米数值须在范围内，最多三位小数",
    )
    cad.validate({**ctx.project.params, k: float(x)})
    return dict(
        **result(
            f"{ctx.project.params[k]:g} → {float(x):g} mm",
            [{"参数": k, "旧值 mm": ctx.project.params[k], "建议 mm": float(x)}],
            ["应用时清空原有图纸定位。请复核后保存。"],
        ),
        patch={k: float(x)},
    )
