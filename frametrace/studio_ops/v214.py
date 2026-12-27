from .v200 import form, field, number, nums, need, dump, label
import math, hashlib
from html import escape


def parameters(prefill=False):
    def src(k):
        return dict(from_op="v214", from_key="data." + k) if prefill else {}

    return [
        number("low", "量程起点", 0, -10000, 10000, **src("low")),
        number("high", "量程终点", 10, -10000, 10000, **src("high")),
        number("value", "显示读数", 5, -10000, 10000, **src("value")),
        number("divisions", "主刻度数", 10, 2, 12, step=1, **src("divisions")),
        field("unit", "表盘单位", "text", "MPa", **src("unit")),
    ]


SPEC = form(
    "分层精密表盘",
    "270° 表盘，等距线性刻度。输出可独立编辑的表圈、尺线、指针、玻璃和铭牌分组，附局部像素坐标。",
    *parameters(),
    field("plate", "铭牌 · 最多 18 个字符", "text", "FT  ·  TEST"),
)


def settings(d):
    low, high = [nums(d[k], -10000, 10000) for k in ("low", "high")]
    need(high - low >= 0.001, "量程终点应比起点至少大 0.001")
    value = nums(d["value"], low, high)
    n = nums(d["divisions"], 2, 12)
    need(type(n) == int, "仅支持整数主分格数量")
    need(
        0 < len(d["unit"].strip()) <= 8 and d["unit"].isprintable(),
        "单位最多 8 个可见字符",
    )

    def xy(v, r):
        a = math.radians(135 + 270 * (v - low) / (high - low))
        return [round(400 + r * math.cos(a), 5), round(400 + r * math.sin(a), 5)]

    return dict(
        low=low,
        high=high,
        value=value,
        unit=d["unit"],
        divisions=n,
        angle_deg=135 + 270 * (value - low) / (high - low),
        tip=xy(value, 275),
        centre=[400, 400],
    ), xy


def draw(d, prefix, style="钛银"):
    data, xy = settings(d)
    plate = escape(label(d["plate"]))
    need(len(plate) <= 18, "铭牌文字超出宽度")
    unit = escape(data["unit"])
    count = data["divisions"]
    low = data["low"]
    span = data["high"] - low
    colors = {
        "钛银": ("#e4eef4", "#4e5c69", "#b4c5cb"),
        "石墨": ("#667480", "#202831", "#414d53"),
    }
    need(style in colors, "材质未定义")
    highlight, shade, mid = colors[style]
    metal = f"""<defs>
 <linearGradient id="{prefix}rim" x2=".8" y2="1"><stop stop-color="{highlight}"/><stop offset=".22" stop-color="{shade}"/><stop offset=".47" stop-color="{mid}"/><stop offset=".64" stop-color="{highlight}"/><stop offset="1" stop-color="{shade}"/></linearGradient>
 <radialGradient id="{prefix}face"><stop stop-color="#1f3443"/><stop offset=".85" stop-color="#172732"/><stop offset="1" stop-color="#071015"/></radialGradient>
 <linearGradient id="{prefix}glare" x1=".12" y1="0" x2=".65" y2=".86"><stop stop-color="#ecffff" stop-opacity=".15"/><stop offset=".55" stop-color="#d4faff" stop-opacity="0"/><stop offset="1" stop-color="#c3e8ff" stop-opacity=".04"/></linearGradient>
 </defs><g id="{prefix}housing"><circle cx="400" cy="400" r="376" fill="url(#{prefix}rim)" stroke="#78888e" stroke-width="3"/><circle cx="400" cy="400" r="347" fill="none" stroke="#131d22" stroke-width="6"/><circle cx="400" cy="400" r="335" fill="url(#{prefix}face)"/></g>"""
    core = '<g text-anchor="middle" font-family="system-ui,sans-serif" fill="#e9fbff">'
    core += '<g id="scale">'
    for i in range(count * 5 + 1):
        v = low + span * i / (count * 5)
        major = i % 5 == 0
        x, y = xy(v, 280 if major else 294)
        u, w = xy(v, 311)
        c = "#90e5d7" if major else "#b6cbd6"
        core += f'<path d="M{x},{y}L{u},{w}" stroke="{c}" stroke-width="{5 if major else 2.3}"/>'
        if major:
            x, y = xy(v, 247)
            txt = f"{v:.7g}"
            need(len(txt) <= 9, "刻度文字过长，请调整量程或分格")
            core += f'<text x="{x}" y="{y + 9}" font-size="{min(28, 120 // len(txt))}">{txt}</text>'
    core += f'</g><g id="plate"><text x="400" y="522" font-size="24" fill="#8bdcca">{unit}</text><rect x="296" y="572" width="208" height="42" rx="6" fill="#0a161c" stroke="#637a88"/><text x="400" y="600" font-size="16">{plate}</text></g>'
    angle = data["angle_deg"]
    core += f'<g id="needle" transform="rotate({angle} 400 400)"><path d="M350 383L675 400L350 417Z" fill="#f58b47"/><path d="M393 396L674 400L393 401Z" fill="#ffd38c"/></g><circle cx="400" cy="400" r="30" stroke="#d5e5e6" stroke-width="5" fill="#253339"/></g>'
    data["core_sha256"] = hashlib.sha256(core.encode()).hexdigest()
    glass = f'<g id="{prefix}glass"><circle cx="400" cy="400" r="333" fill="url(#{prefix}glare)"/><path d="M96 342 A306 306 0 0 1 440 92" stroke="#e1fefe" stroke-opacity=".19" fill="none" stroke-width="3"/></g>'
    return data, metal + core.replace('id="', f'id="{prefix}') + glass


def frame(inner, view="0 0 800 800"):
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="960" height="960" viewBox="{view}">{inner}</svg>'


def run(ctx, d):
    data, body = draw(d, "FT-")
    (ctx.out / "dial.svg").write_text(frame(body))
    dump(ctx, "dial.json", dict(data=data, plate=d["plate"]))
    return dict(
        summary=f"{data['value']:g} {d['unit']} · 顺时针 {data['angle_deg']:g}°",
        data=data,
        rows=[
            {
                "局部坐标系": "800 × 800 · 左上原点",
                "中心 X / Y": "400 / 400",
                "指尖 X": data["tip"][0],
                "指尖 Y": data["tip"][1],
            }
        ],
        warnings=["示意模型，仅用于讲解，不提供计量认证。"],
    )
