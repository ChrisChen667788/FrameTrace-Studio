"""Revalidate optics study and produce a private offline contact sheet with toggleable signals."""

import argparse
import base64
import io
import json
from functools import lru_cache
from html import escape
from pathlib import Path

from PIL import Image

from frametrace.cg_field import digest, require, sources
from frametrace.cg_optics import cpu, photo
from frametrace.storage_profile import storage_root
from tools.cg_optics import inspect

HEADER = """<!DOCTYPE html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<title>镜证 · 现场取样</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:1290px;padding:4vw;color:#efece6;background:#131617;font:15px/1.65 system-ui,sans-serif;font-variant-numeric:tabular-nums}
header{border-bottom:1px solid #4a5053;padding-bottom:26px}header b,summary{color:#a3dad3;letter-spacing:.05em}h1{font-size:clamp(28px,4vw,42px);margin:12px 0}h2{font-weight:600;font-size:21px;margin:36px 0 8px}
p{margin:5px 0 14px;color:#b7c1c5}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,322px),1fr));gap:14px;margin-top:16px}
article{background:#1c2022;border:1px solid #353d40;border-radius:10px;overflow:hidden}
h3{font-size:16px;margin:14px 16px;display:flex;justify-content:space-between;gap:6px;flex-wrap:wrap;overflow-wrap:anywhere}section{margin:14px 16px;font-size:14px;color:#c7d2d8}code{color:#dae5e7}
strong{color:#facc85;font-weight:500}.ok{color:#a3dad3}.chip{display:inline-block;width:.9em;height:.9em;margin-right:6px;border-radius:2px;outline:1px solid #ffffff33}
figure{margin:0;position:relative;background:#101212}img{display:block;width:100%;height:220px;object-fit:contain}figure img+img{position:absolute;inset:0;display:none}
label{display:inline-block;padding:5px 10px;font-size:14px;border:1px solid #515b60;border-radius:6px;cursor:pointer;margin:0 0 14px 5px}
label:first-of-type{margin-left:16px}input{opacity:0;position:absolute;width:1px;height:1px}input:focus-visible+label{outline:2px solid white}input:checked+label{background:#b3dcd6;color:#172325;border-color:#b3dcd6}
input.a:checked~figure .a,input.b:checked~figure .b,input.c:checked~figure .c{display:block}small{color:#b6bdc2;font-weight:400}
</style>
<header><b>镜证 &nbsp; / &nbsp; 现场取样 &nbsp; · &nbsp; 仅供本地复核</b><h1>设备实拍与镜头核查</h1>"""


def preview(pixels):
    picture = Image.fromarray(pixels)
    picture.thumbnail((800, 540))
    data = io.BytesIO()
    picture.save(data, format="PNG")
    return "data:image/png;base64," + base64.b64encode(data.getvalue()).decode()


def card(index, title, badge, description, region, layers):
    _, np = cpu()
    controls = ""
    imgs = f'<img alt="取样区域" src="{preview(region)}">'
    for i, (label, mask, color) in enumerate([("取样区", None, None)] + layers):
        key = f"opt{index}-{i}"
        css = "xabc"[i]
        checked = "checked" if i == 0 else ""
        controls += f'<input type="radio" class="{css}" id="{key}" name="opt{index}" {checked}><label for="{key}">{label}</label>'
        if i:
            rgba = np.zeros(mask.shape + (4,), np.uint8)
            rgba[mask] = color
            imgs += f'<img alt="{label}" class="{css}" src="{preview(rgba)}">'
    return f"<article><h3>{escape(title)}{badge}</h3>{controls}<figure>{imgs}</figure><section>{description}</section></article>"


def build(plan, study, dst):
    _, np = cpu()
    root = storage_root()
    require(
        dst.absolute() == dst.resolve()
        and dst.suffix == ".html"
        and (not root or root / "projects" in dst.resolve().parents),
        "请使用工作盘项目目录",
    )
    raw = plan.read_bytes()
    report = (study / "report.json").read_bytes()
    summary = inspect(plan, study, True)
    require(
        raw == plan.read_bytes() and report == (study / "report.json").read_bytes(),
        "原始清单或报告变动",
    )
    r = json.loads(report)
    src = sources(plan.parent, json.loads(raw)["sources"])

    @lru_cache(maxsize=2)
    def img(source):
        return photo(src[source]).pixels

    text = (
        HEADER
        + " &nbsp; · &nbsp; ".join(f"{k} {v}" for k, v in summary["metrics"].items())
        + "</header>"
    )
    groups = [
        (
            "pairs",
            "双视图配准",
            "青色为共同可见区域内的变化候选，灰色为无效区。误差按分析像素计，P90 大于 3 时需重查。变化可能来自视角、光照或运动。",
        ),
        (
            "patches",
            "材质取样",
            "色片表示当前曝光下的观测值。橙色标记局部暗痕，粉色标记暖色偏移。请结合参考照排查阴影和反光，勿直接认定锈蚀或磨损。",
        ),
    ]
    for group, heading, desc in groups:
        if not r[group]:
            continue
        text += f'<h2>{heading}</h2><p>{desc}</p><div class="grid">'
        for uid, item in r[group].items():
            if group == "pairs" and item["alignment"] is None:
                text += f"<article><h3>{escape(uid)}</h3><section>视差候选，待核。全局平面模型未通过，暂停变化图层。</section></article>"
                continue
            p = study / (uid + ".npz")
            require(not p.is_symlink() and digest(p) == r["maps"][uid], "图层内容改变")
            with np.load(p, allow_pickle=False) as m:
                if group == "pairs":
                    v = item["plane"]
                    a = item["alignment"]
                    x, y, u, t = a["roi"]
                    source = next(
                        k for k, s in src.items() if s.sha256 == item["first"]
                    )
                    badge = (
                        "<strong>平面超差</strong>"
                        if v["review_required"]
                        else '<strong class="ok">平面误差达标</strong>'
                    )
                    depth = (
                        "视差候选，待核"
                        if item["pose"]["eligible"]
                        else "视差不足，禁用测深"
                    )
                    detail = f"双向匹配 {v['matches']} 对 · 留出 {v['holdout_count']} 对<br>误差 P50 / P90　{v['holdout_median_px']:.2f} / {v['holdout_p90_px']:.2f} px<br>变化 {a['change_candidate_pct']:.2f}% · {depth}"
                    layers = [("变化", m["changed"], [0, 250, 225, 188])]
                else:
                    source = item["source"]
                    x, y, u, t = item["analyzed_rect"]
                    hue = item["observed_srgb_hex"]
                    badge = f'<code><i class="chip" style="background:{hue}"></i>{hue}</code>'
                    axis = item["texture_axis_deg"]
                    msg = "方向较弱" if axis is None else f"纹理轴 {axis:.1f}°"
                    detail = f"暗痕 {item['review_dark_pct']:.2f}% · 暖色 {item['review_warm_pct']:.2f}%<br>曝光裁剪 {item['clipped_pct']:.2f}% · {msg}"
                    layers = [
                        ("暗痕", m["dark"], [255, 160, 65, 205]),
                        ("暖色", m["warm"], [255, 87, 145, 190]),
                    ]
                layers.append(("无效区", ~m["valid"], [157, 170, 177, 204]))
                text += card(uid, uid, badge, detail, img(source)[y:t, x:u], layers)
        text += "</div>"
    for uid, row in r["rows"].items():
        text += f"<h2>投影节距 · {escape(uid)}</h2><p>{len(row['points'])} 个人工点位 · 中位数 {row['median_pitch_px']:.2f} 原图像素 · 无独立尺度，保留像素单位</p>"
    text += (
        "<h2>独立复核待办</h2>"
        + "".join("<p>" + escape(v) + "</p>" for v in summary["pending"])
        + "</html>"
    )
    img.cache_clear()
    with dst.open("x", encoding="utf-8") as f:
        f.write(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("plan", "study", "dst"):
        parser.add_argument(key, type=Path)
    build(**vars(parser.parse_args()))
