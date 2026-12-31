"""A single cue sheet drives a timed chart, narration script and subtitles."""

from decimal import ROUND_HALF_UP, Decimal
from xml.sax.saxutils import escape

from ..production_lab.core import encode

# Never use translated field labels to find source numbers.
SCENES = {
    401: (
        "flange",
        "法兰接管 · 标称尺寸",
        "mm",
        ("名义外径", "nominal_mm.0"),
        ("总高", "nominal_mm.2"),
    ),
    411: (
        "gauge",
        "装配 · 两端孔径差",
        "mm",
        ("入口径差", "inlet_mm"),
        ("出口径差", "outlet_mm"),
    ),
    421: (
        "water",
        "选矿 · 回水与补水",
        "m³/h",
        ("回水流量", "return_m3h"),
        ("补水流量", "makeup_m3h"),
    ),
    431: (
        "steam",
        "电厂 · 抽汽热账",
        "kW",
        ("轴功率", "shaft_kw"),
        ("供热功率", "heat_kw"),
    ),
    441: (
        "service",
        "检修 · 故障与修复",
        "h",
        ("平均故障间隔", "mtbf_h"),
        ("平均修复时间", "mttr_h"),
    ),
    501: (
        "citation",
        "企业知识 · 原文引证",
        "处",
        ("匹配引证", "matched"),
        ("未通过引证", "failed"),
    ),
    511: (
        "capacity",
        "服务产能 · 分时试排",
        "件",
        ("4 小时完成", "done_4h"),
        ("8 小时完成", "done_8h"),
        ("24 小时完成", "done_24h"),
        ("24 小时积压", "backlog_24h"),
    ),
    531: (
        "storage",
        "外拍 · 素材空间",
        "字节",
        ("源素材", "source_bytes"),
        ("代理素材", "proxy_bytes"),
    ),
}


def recipes():
    return [{"id": v[0], "title": v[1], "step": k} for k, v in SCENES.items()]


def _clock(ms):
    return f"00:00:{ms // 1000:02d},{ms % 1000:03d}"


def _formatted(value):
    v = Decimal(str(value))
    if not v.is_finite() or v < 0 or v > Decimal(10) ** 18:
        raise ValueError("此图表仅支持 0 至 10¹⁸ 的非负有限指标")
    n = v.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    if v and not n:
        return "小于 0.001"
    s = format(n, "f").rstrip("0").rstrip(".")
    return ("约 " if n != v else "") + s


def _chart(sheet):
    cues = sheet["cues"]
    peak = max(c["value"] for c in cues) or 1
    bars = []
    for i, c in enumerate(cues):
        y = 230 + i * min(148, 300 // (len(cues) - 1))
        color = "#5eead4" if i % 2 == 0 else "#f9c56e"
        w = round(750 * (c["value"] / peak), 4)
        bars.append(f'''<g transform="translate(72 {y})">
          <text y="-19" font-size="24" fill="#cad9ed">{escape(c["label"])}</text>
          <rect width="750" height="17" rx="7" fill="#28394e"/>
          <rect width="0" height="17" rx="7" fill="{color}">
             <animate attributeName="width" begin="{c["start"]}ms" dur="650ms" from="0" to="{w}" fill="freeze"/>
          </rect>
          <text x="1136" y="15" text-anchor="end" font-size="{28 if len(c["display"]) < 16 else 20}" fill="{color}">{escape(c["display"])}</text>
          </g>''')
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1280 720" font-family="sans-serif" fill="#f2f6ff">
    <rect width="1280" height="720" fill="#0e1929"/>
    <text x="72" y="59" font-size="17" letter-spacing="2" fill="#5eead4">镜证   /   工程核稿   ·   {sheet["step"]}</text>
    <text x="72" y="123" font-size="41">{escape(sheet["title"])}</text>
    <text x="1208" y="119" font-size="20" text-anchor="end" fill="#bdcadb">单位　{escape(sheet["unit"])}</text>
    <path d="M72 158H1208 M72 612H1208" stroke="#35465b"/>
    {"".join(bars)}
    <text x="72" y="666" font-size="20" fill="#b1c2da">同图共用零基线　·　长度按本组最大值缩放</text>
    <text x="1208" y="666" font-size="20" text-anchor="end" fill="#b1c2da">{"教学样例" if sheet["sample"] else "待核稿"}　/　{sheet["source"][:12]}</text>
    </svg>""".encode()


def build(step, data, source, sample):
    key, title, unit, *metrics = SCENES[step]
    cues = []
    for i, (label, path) in enumerate(metrics):
        v = data
        for field in path.split("."):
            v = v[int(field)] if type(v) is list else v[field]
        if type(v) not in (float, int):
            raise ValueError("讲解字段缺少数值")
        display = f"{_formatted(v)} {unit}"
        cues.append(
            {
                "label": label,
                "path": path,
                "value": v,
                "display": display,
                "start": i * 3000,
                "end": (i + 1) * 3000,
                "text": f"{label}为{display}。",
            }
        )
    sheet = {
        "step": step,
        "recipe": key,
        "title": title,
        "unit": unit,
        "sample": sample,
        "source": source,
        "cues": cues,
        "ms": cues[-1]["end"],
    }
    return {
        "brief.json": encode(sheet),
        "brief.svg": _chart(sheet),
        "brief.txt": ("\n".join(c["text"] for c in cues) + "\n").encode(),
        "brief.srt": "".join(
            f"{i}\n{_clock(c['start'])} --> {_clock(c['end'])}\n{c['text']}\n\n"
            for i, c in enumerate(cues, 1)
        ).encode(),
    }
