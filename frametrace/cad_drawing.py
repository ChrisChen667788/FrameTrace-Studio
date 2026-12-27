"""Orthographic views rendered from canonical, validated parameters only."""

import json


def render(p, dims):
    w, h, bore, centres = dims
    sleeve = p["kind"] == "sleeve"
    rail = p["kind"] == "rail"
    flange = p["kind"] == "flange"
    circular = flange or sleeve
    t = p["thickness"]
    r = p.get("hole_diameter", 0) / 2
    # Both orthographic projections use the same scale and centre line.
    s = min(420 / w, 355 / h, 135 / t)
    cx, cy, side = 333, 348, 791
    left, top = cx - s * w / 2, cy - s * h / 2
    right, bottom = cx + s * w / 2, cy + s * h / 2
    l2, r2 = side - t * s / 2, side + t * s / 2
    title = {
        "flange": "法兰",
        "panel": "仪器面板",
        "sleeve": "轴套",
        "rail": "多孔仪表板",
    }[p["kind"]]
    secondary = "环形安装孔" if flange else "矩形安装孔"
    code = p["kind"].upper()
    out = [
        f'''<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="720" viewBox="0 0 1120 720" role="img" aria-label="{title}标称尺寸图">
<metadata id="frametrace-dimensions">{json.dumps(p, sort_keys=True, separators=(",", ":"))}</metadata>
<defs>
<pattern id="grid" width="28" height="28" patternUnits="userSpaceOnUse"><path d="M28 0H0V28" fill="none" stroke="#203343" stroke-width=".65"/></pattern>
<marker id="arr" orient="auto-start-reverse" refX="5" refY="3" markerWidth="7" markerHeight="6"><path d="M0 0L6 3L0 6Z" fill="#84dbcb"/></marker>
<style>
text{{font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif;fill:#e5eff3;font-size:18px}}
.small{{font-size:15px;fill:#b3c8d4}} .label{{font-size:16px;fill:#95ebd7;letter-spacing:1px}}
.big{{font-weight:600;font-size:25px}} .dim{{fill:none;stroke:#84dbcb;stroke-width:1.4}}
.cross{{stroke:#65abce;stroke-width:1.1;stroke-dasharray:12 5 2 5;fill:none}}
.body{{fill:#1a3245;stroke:#d4e4ef;stroke-width:2}}
.hole{{fill:#0b1420;stroke:#9ee6d6;stroke-width:1.8}}
</style></defs>
<rect width="1120" height="720" fill="#0d1721"/>
<rect x="24" y="91" width="1072" height="493" fill="url(#grid)" stroke="#344b5c"/>
<text x="40" y="52" class="big">{title} · 标称尺寸</text>
<text x="1075" y="50" text-anchor="end" class="label">FT / {code}　 ·　 mm</text>
<text x="49" y="124" class="small">01　正视</text><text x="683" y="124" class="small">02　右视</text>
<path d="M640 92V584" stroke="#344b5c"/>
<rect class="body" x="{l2:g}" y="{top:g}" width="{t * s:g}" height="{h * s:g}"/>'''
    ]
    if circular:
        out.append(f'<circle cx="{cx}" cy="{cy}" r="{w * s / 2:g}" class="body"/>')
        if flange:
            out.append(
                f'<circle cx="{cx}" cy="{cy}" r="{s * p["pitch_diameter"] / 2:g}" class="cross"/>'
            )
    else:
        out.append(
            f'<rect class="body" x="{left:g}" y="{top:g}" width="{s * w:g}" height="{s * h:g}"/>'
        )
    hidden = set()
    for (x, y), radius in [((0, 0), bore)] + [(pt, r) for pt in centres]:
        a, b = cx + x * s, cy - y * s
        out.append(f'<circle class="hole" cx="{a:g}" cy="{b:g}" r="{radius * s:g}"/>')
        out.append(f'<path class="cross" d="M{a - 6:g} {b:g}h12M{a:g} {b - 6:g}v12"/>')
        hidden.update([round(b + radius * s, 6), round(b - radius * s, 6)])
    for pos in sorted(hidden):
        out.append(
            f'<path stroke="#95b3c8" stroke-width="1.1" stroke-dasharray="5 4" d="M{l2:g} {pos:g}H{r2:g}"/>'
        )
    out.append(
        f'<path class="cross" d="M58 {cy}H1030M{cx} {top - 15:g}V{bottom + 17:g}M{side} {top - 15:g}V{bottom + 17:g}"/>'
    )
    for a, b, label in [
        (left, right, ("Ø " if circular else "") + f"{w:.9g}"),
        (l2, r2, f"t {t:.9g}"),
    ]:
        out.append(
            f'<path class="dim" d="M{a:g} {bottom:g}V570M{b:g} {bottom:g}V570" opacity=".66"/>'
        )
        out.append(
            f'<path class="dim" d="M{a:g} 559H{b:g}" marker-start="url(#arr)" marker-end="url(#arr)"/>'
        )
        out.append(
            f'<text text-anchor="middle" class="label" x="{(a + b) / 2:g}" y="551">{label}</text>'
        )
    out.append(
        f'<path class="dim" d="M{r2:g} {top:g}H971M{r2:g} {bottom:g}H971" opacity=".66"/>'
    )
    out.append(
        f'<path class="dim" d="M961 {top:g}V{bottom:g}" marker-start="url(#arr)" marker-end="url(#arr)"/>'
    )
    out.append(f'<text x="983" y="{cy - 9}" class="label">{h:.9g}</text>')
    if sleeve:
        secondary = "外径"
        feature = f"Ø {w:.9g}"
    elif rail:
        secondary = "两列安装孔"
        feature = (
            f"X 边距 {p['edge_x']:.9g} · {p['rows']} 孔 · 节距 {p['row_pitch']:.9g}"
        )
    elif flange:
        feature = f"分度圆 Ø {p['pitch_diameter']:.9g}　·　{p['hole_count']} 孔均布"
    else:
        feature = f"孔心边距 X {p['edge_x']:.9g} / Y {p['edge_y']:.9g}"
    middle = (
        ("标称壁厚", f"{w / 2 - bore:.9g}")
        if sleeve
        else ("安装通孔", f"{len(centres)} × Ø {r * 2:.9g}")
    )
    for x, label, value in [
        (49, "中心通孔", f"Ø {2 * bore:.9g}"),
        (317, *middle),
        (687, secondary, feature),
    ]:
        out.append(
            f'<text x="{x}" y="619" class="small">{label}</text><text x="{x}" y="650">{value}</text>'
        )
    out.append(
        '<text x="49" y="693" class="small">参数示意　·　请以尺寸记录为准。未标注制造公差、材料与表面处理，不能据此直接生产。</text></svg>'
    )
    return "\n".join(out) + "\n"
