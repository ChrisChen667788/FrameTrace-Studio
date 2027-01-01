"""Local appearance checks for the wet-grinding drum. Never infer a PBR value from lit pixels."""

import argparse
import html
import json
import re
import statistics
import subprocess
from pathlib import Path

from frametrace.cg_optics import appearance, cpu
from frametrace.cg_proof import plan_for, prefix
from frametrace.cg_render import checked_volume, read, write
from frametrace.fusion import sha

# Deliberately fixed for the F238-240 camera. No automatic tracking of rotating material points.
BOXES = ((1652, 925, 128, 96), (2060, 925, 128, 96), (2350, 925, 128, 96))


def sample_views(movie, expected):
    _, np = cpu()
    if sha(movie) != expected:
        raise ValueError("画面不符")
    out = {}
    for x, y, w, h in BOXES:
        raw = subprocess.check_output(
            [
                "nice",
                "-n",
                "14",
                "ffmpeg",
                "-v",
                "error",
                "-xerror",
                "-nostdin",
                "-threads",
                "1",
                "-filter_threads",
                "1",
                "-i",
                str(movie),
                "-an",
                "-vf",
                f"crop={w}:{h}:{x}:{y},scale=in_color_matrix=bt709:in_range=tv:out_range=full,format=rgb24",
                "-fps_mode",
                "passthrough",
                "-f",
                "rawvideo",
                "pipe:1",
            ]
        )
        pixels = np.frombuffer(raw, dtype="u1").reshape(3, h, w, 3)
        for n, img in enumerate(pixels, 238):
            try:
                stats, _ = appearance(img)
                rec = dict(box=[x, y, w, h], valid=True, **stats)
            except ValueError as err:
                if str(err) != "曝光裁剪过多":
                    raise
                rec = {"box": [x, y, w, h], "valid": False}
            out.setdefault(str(n), []).append(rec)
    if sha(movie) != expected:
        raise ValueError("审片时媒体发生变化")
    return out


def rows(report, views):
    items = []
    for group, samples in [
        ("设备照", [report["patches"][k] for k in ("drum", "drum2")])
    ] + [("F" + key, group) for key, group in views.items()]:
        for j, r in enumerate(samples, 1):
            label = f"{group} · {j}"
            if not r.get("valid", True):
                items.append([label, None, None, None])
                continue
            color = r["observed_srgb_hex"]
            if not re.fullmatch("#[A-Fa-f0-9]{6}", color):
                raise ValueError("样本色值格式有误")
            r8, g8, b8 = bytes.fromhex(color[1:])
            items.append([label, color, r8 - b8, statistics.median((r8, g8, b8))])
    return items


def gallery(doc):
    parts = []
    for label, color, bias, midtone in doc["samples"]:
        label = html.escape(label)
        if color is None:
            parts.append(
                f'<tr><th>{label}</th><td colspan="3">裁剪过多，排除</td></tr>'
            )
            continue
        parts.append(
            f'<tr><th>{label}</th><td><i style="background:{color}"></i>{color}</td><td>{bias:+}</td><td>{midtone}</td></tr>'
        )
    return (
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>镜证 · 筒体表面复核</title>
<style>body{font:15px/1.6 system-ui;background:#11151b;color:#eef2f5;max-width:900px;margin:auto;padding:3vw}p,li{color:#b7c6cf}b{color:#88dbcc}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}td,th{border-bottom:1px solid #34404d;text-align:left;padding:8px 4px}i{display:inline-block;width:min(17vw,200px);height:26px;vertical-align:middle;border-radius:3px;margin-right:10px}tr:nth-child(3),tr:nth-child(5),tr:nth-child(8){border-bottom:2px solid #8ca2ab}@media(max-width:480px){i{display:block;width:76px}body{font-size:13px}}</style>
<b>镜证　/　材质参考</b><h1>筒体表面与实拍取样</h1>
<p>两处实拍来自同一张照片，精渲按同一屏幕位置取三个区域。负值表示蓝通道高于红通道。末帧为待修复样本，排除在配色判断之外。</p>
<table><tr><th>位置</th><th>观测中位色</th><th>红 − 蓝</th><th>三通道中值</th></tr>"""
        + "".join(parts)
        + """</table>
<h2>下一次采集</h2><ol><li>由现场团队提供同一静止筒体多角度原片，标记焊缝、检修盖、螺栓和两处独立尺寸。运动筒体影像仅供外观观察。</li><li>同焦段、对焦距离和画幅另拍标定板。用独立角点复查畸变，记录机身和镜头设置。</li><li>同一区域分别采集色卡、偏振对照和斜向照明细节。按部位分开整理底漆、积尘、油膜与裸金属，保留独立视角复核。</li></ol>
<p>比较的是照片显示值与视频按 BT.709 矩阵还原后的 RGB 码值。照明、白平衡、视角、显示变换和尺度均未统一。禁止据此自动改写反照率、金属度、粗糙度或磨损深度。</p></html>"""
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ["queue", "project", "report", "dest"]:
        p.add_argument(key, type=Path)
    a = p.parse_args()
    base = checked_volume()
    if base and (
        base / "render" not in a.queue.resolve().parents
        or any(
            base / "projects" not in x.resolve().parents
            for x in [a.dest, a.report, a.project]
        )
    ):
        p.error("使用工作盘原件")
    cfg = plan_for(a.queue, a.project)
    _, clips = prefix(a.queue, cfg, 240)
    name, fingerprint = clips[-1]
    if name != "0238-0240.mp4":
        p.error("需要原始首镜末三帧")
    before = sha(a.report)
    field = read(a.report)
    if field["schema"] != "frametrace.optics/1" or any(
        field["patches"][k]["basis"] != "appearance_only" for k in ("drum", "drum2")
    ):
        p.error("需要原外观参考")
    regions = sample_views(a.queue / name, fingerprint)
    doc = {
        "job": cfg["job"],
        "clip": fingerprint,
        "photos": before,
        "regions": regions,
        "samples": rows(field, regions),
        "color_basis": "display_codes_only",
        "exclude_frames": [240],
        "material_update": False,
        "signed_off": False,
    }
    if sha(a.report) != before:
        raise ValueError("摄影记录变化")
    a.dest.mkdir(mode=0o700)
    write(a.dest / "match.json", doc)
    (a.dest / "index.html").write_text(gallery(doc))
    print(json.dumps(doc["samples"], ensure_ascii=False))


if __name__ == "__main__":
    main()
