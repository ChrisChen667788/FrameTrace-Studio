"""Pair local evidence and existing render thumbnails without claiming calibration."""

import argparse
import csv
import math
import re
import shutil
from html import escape
from pathlib import Path
from statistics import median

from PIL import Image, ImageOps

from frametrace.cg_field import require
from frametrace.cg_optics import appearance, cpu
from frametrace.cg_render import checked_volume, digest, read, receipt
from frametrace.fusion import sha
from tools.cg_field import encode
from tools.cg_field import run as replay


def checked(record):
    path = Path(record["file"])
    require(
        path.is_absolute()
        and path.resolve(strict=True) == path
        and path.is_file()
        and path.stat().st_size <= 512 * 1024**2
        and sha(path) == record["sha256"],
        "本机素材、路径或摘要已变",
    )
    return path


def compare_geometry(plan, report, site):
    require(
        report["scope"] == "model_only"
        and not report["independent_acceptance"]
        and report["driver_job"] == plan["job"]
        and report["sha256"] == plan["blend"],
        "不是本次装配",
    )
    require(
        site["scope"] == "design_only"
        and site["working_diameter_mm"] is None
        and type(report["mesh_vertices"]) is int
        and report["mesh_vertices"] > 0,
        "缺少设计依据或几何记录",
    )
    require(
        type(report["speed_label_rpm"]) in (int, float)
        and 0 <= report["speed_label_rpm"] < 1000,
        "无效动画标签",
    )
    dims = [2 * report["radial_m"][1], report["axial_m"][1] - report["axial_m"][0]]
    for actual, key in zip(
        dims, ("nominal_diameter_m", "nominal_length_m"), strict=True
    ):
        require(
            0 < actual < 100 and math.isclose(actual, report[key], abs_tol=1e-8),
            "包络记录自相矛盾",
        )
    delta = [
        1000 * d - v
        for d, v in zip(
            dims, (site["nominal_diameter_mm"], site["nominal_length_mm"]), strict=True
        )
    ]
    return {
        "scope": "model_vs_nominal_only",
        "model_m": dims,
        "delta_mm": delta,
        "matches_rounded_mm": all(abs(v) < 0.5 for v in delta),
        "mesh_vertices": report["mesh_vertices"],
        "teaching_rpm": report["speed_label_rpm"],
        "working_diameter_mm": None,
        "measured_rpm": None,
    }


def observed(path, boxes):
    """Measure displayed values only, without re-saving or changing the input."""
    with Image.open(path, formats=["JPEG", "PNG"]) as src:
        require(
            src.width * src.height <= 64000000 and src.width > 0 and src.height > 0,
            "画幅无效",
        )
        src.verify()
    with Image.open(path, formats=["JPEG", "PNG"]) as src:
        img = ImageOps.exif_transpose(src).convert("RGB")
        values = []
        for rect in boxes:
            a, b, c, d = rect
            require(
                all(type(x) is int for x in rect)
                and 0 <= a < c <= img.width
                and 0 <= b < d <= img.height
                and min(c - a, d - b) >= 32,
                "采样框不在有效范围",
            )
            _, np = cpu()
            stats, _ = appearance(np.array(img.crop(rect)))
            require(
                re.fullmatch("#[0-9A-F]{6}", stats["observed_srgb_hex"]), "颜色不合法"
            )
            values.append({"box": rect, **stats})
        result = {
            "size": list(img.size),
            "regions": values,
            "ext": ".jpg" if src.format == "JPEG" else ".png",
        }
        if values:
            colors = [r["observed_srgb_hex"] for r in values]
            result["median_red_minus_blue"] = median(
                int(s[1:3], 16) - int(s[5:7], 16) for s in colors
            )
        return result


def frame_binding(queue, plan, source):
    frame = source["frame"]
    require(type(frame) is int and 1 <= frame <= 1440, "原帧编号无效")
    spans = [(a, b) for a, b in plan["ranges"] if a <= frame <= b]
    require(len(spans) == 1 and spans[0][1] - spans[0][0] < 24, "分段不唯一或过长")
    a, b = spans[0]
    proof = receipt(queue, plan, list(range(a, b + 1)))
    require(
        proof and proof["clip"]["sha256"] == source["clip"], "原片段与缩图登记不匹配"
    )


def inventory(manifest):
    data = read(manifest)
    require(
        data["schema"] == "ft.local-field.v1" and 1 <= len(data["images"]) <= 64,
        "本机复核清单不符",
    )
    design = checked(data["design"])
    report = checked(data["design_check"])
    replay(design, report, verify=True)
    doc = read(report)
    prior = read(checked(data["historic"]))
    require(
        all(
            doc["checks"][key] == prior["checks"][key]
            for key in ("mill", "crush", "route")
        )
        and doc["sources"][0] in prior["sources"],
        "未能复演历史设计证据",
    )
    plan = read(checked(data["plan"]))
    require(
        plan["job"] == digest({k: v for k, v in plan.items() if k != "job"})
        and plan["blend"] == sha(checked(data["blend"])),
        "工程或任务清单不符",
    )
    site = doc["checks"]["mill"]["result"]
    geometry = compare_geometry(plan, read(checked(data["geometry"])), site)
    with checked(data["eos_index"]).open(encoding="utf-8-sig") as fp:
        rows = {r[0]: r for r in csv.reader(fp)}
    photos = []
    for n, source in enumerate(data["images"]):
        path = checked(source)
        fields = {k: source[k] for k in ("kind", "title", "note", "label", "sha256")}
        if "camera_id" in source:
            ref = rows[source["camera_id"]]
            require(
                (source["camera_clock"], source["original_size"], source["camera_sha"])
                == (ref[1], int(ref[-2]), ref[-1])
                and ref[-1] != source["sha256"],
                "历史索引与缩图记录不匹配",
            )
            fields.update(camera_id=ref[0], camera_clock=ref[1], archive_sha=ref[-1])
        if "frame" in source:
            frame_binding(Path(data["plan"]["file"]).parent, plan, source)
            fields.update(frame=source["frame"], clip=source["clip"])
        sample = observed(path, source["boxes"])
        fields.update(sample)
        fields["name"] = f"ref-{n + 1:02d}" + fields.pop("ext")
        require(sha(path) == fields["sha256"], "读图期间有变更")
        photos.append(fields)
    require(len({p["sha256"] for p in photos}) == len(photos), "重复图片")
    return {
        "schema": "ft.field-replay.v1",
        "manifest": sha(manifest),
        "job": plan["job"],
        "design": site,
        "anchors": doc["checks"],
        "geometry": geometry,
        "photos": photos,
        "pending": doc["pending"],
        "calibrated": False,
        "independent_acceptance": False,
        "simulation_updates": [],
    }


def page(doc):
    g = doc["geometry"]
    spec = doc["design"]
    style = """*{box-sizing:border-box}body{margin:auto;max-width:1180px;padding:30px 4%;background:#13171a;color:#f0f4f5;font:16px/1.6 system-ui}aside,small,p{color:#bac7ce}a{color:#94d5e5}b{color:#ffc683}article,section{border-top:1px solid #364148;padding:16px 0}div{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:15px 26px}img{width:100%;aspect-ratio:16/10;object-fit:contain;background:#0e1011;border-radius:5px}em{display:inline-block;width:15px;height:15px;border:1px solid #aaa;border-radius:3px;vertical-align:middle}small{overflow-wrap:anywhere}button{color:white;background:#304551;font:inherit;padding:7px 11px;border:0;border-radius:5px;cursor:pointer}figure{position:relative;margin:0}svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;display:none}body.show svg{display:block}h1,h2,h3{margin:6px 0}p{margin:8px 0}@media(max-width:680px){div{grid-template-columns:1fr}body{font-size:15px}}"""
    head = f"""<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none';img-src 'self' file:;style-src 'unsafe-inline';script-src 'unsafe-inline'"><style>{style}</style><title>现场与装配复核</title>
<small>FRAMETRACE　/　FIELD REVIEW</small><h1>球磨机 · 现场与装配对照</h1>
<b>私有资料　·　现场参数未标定　·　未签收</b>
<section><h2>设计与模型</h2>
<p>环评征求意见稿 · PDF 第 68、112 页。名义规格 Φ{spec["nominal_diameter_mm"] / 1000:g} × {spec["nominal_length_mm"] / 1000:.2f} m，装机 {spec["rated_kw"]:g} kW。{spec["sieve_um"]:g} μm 通过 {spec["passing_percent"]:g}% 是设计单点，不能推算实际 P80。</p>
<p>当前工程的筒壳基础网格共 {g["mesh_vertices"]:,} 个顶点。模型外包络 Φ{g["model_m"][0]:.4f} × {g["model_m"][1]:.4f} m，与设计值按毫米取整{"一致" if g["matches_rounded_mm"] else "有差异"}。教学标签 {g["teaching_rpm"]:g} rpm。有效工作内径和现场转速仍需实测。</p><details><summary>展开 PDF 原文定位</summary>"""
    for row in doc["anchors"].values():
        anchors = row["result"].get("excerpts", [row["result"]])
        for x in anchors:
            head += f"<p>PDF p.{x['page']}　{escape(x['quote'])}</p>"
    head += """</details></section><h2>现场记录与渲染外观</h2><p>选取同类表面区域，点图打开对应副本。缩图中显示的颜色受照明、视角及压缩影响。色块为观测 RGB，不能直接写作材质参数。相机时刻未经校时。</p><button aria-pressed="false" onclick="this.setAttribute('aria-pressed',document.body.classList.toggle('show'))">显示或隐藏取样框</button><div>"""
    for p in doc["photos"]:
        w, h = p["size"]
        rects = ""
        colors = ""
        for row in p["regions"]:
            x, y, x1, y1 = row["box"]
            rects += f'<rect x="{x}" y="{y}" width="{x1 - x}" height="{y1 - y}" stroke="#ffc065" vector-effect="non-scaling-stroke" stroke-width="2" fill="none"/>'
            code = row["observed_srgb_hex"]
            colors += f'<em style="background:{code}"></em> {code}　'
        head += f"""<article><h3>{escape(p["title"])}</h3><figure><a href="{p["name"]}"><img src="{p["name"]}" alt="{escape(p["title"])}"></a><svg viewBox="0 0 {w} {h}">{rects}</svg></figure>
<small>{escape(p["label"])}　{escape(p["kind"])}　{w} × {h}　{escape(p.get("camera_clock", ""))}</small><p>{colors}</p><p>{escape(p["note"])}</p></article>"""
    return (
        head
        + """</div><section>下一次取证请补同步测速和尺度参照、设备铭牌、同工况给排料干筛、落锤与留样、带色卡实拍。<p><a href="evidence.json">复核清单与哈希</a></p></section></html>"""
    )


def build(manifest, out, verify=False):
    require(not out.is_symlink() and out.resolve() == out, "输出路径不得回溯或指向链接")
    checksum = sha(manifest)
    data = read(manifest)
    doc = inventory(manifest)
    require(checksum == doc["manifest"] == sha(manifest), "执行期间材料清单发生改变")
    if not verify:
        out.mkdir(mode=0o700)
    for image, source in zip(doc["photos"], data["images"], strict=True):
        dest = out / image["name"]
        if not verify:
            with checked(source).open("rb") as f, dest.open("xb") as target:
                shutil.copyfileobj(f, target)
        require(
            not dest.is_symlink() and sha(dest) == image["sha256"], "缩图副本不一致"
        )
    for name, blob in (
        ("index.html", page(doc).encode()),
        ("evidence.json", encode(doc)),
    ):
        target = out / name
        if not verify:
            with target.open("xb") as stream:
                stream.write(blob)
        require(
            not target.is_symlink() and target.read_bytes() == blob,
            "本机复核材料不一致",
        )
    return digest(doc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "verify"])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    root = checked_volume()
    require(
        root
        and all(
            p.resolve() == p and root / "projects" in p.parents
            for p in (args.out, args.manifest)
        ),
        "指定项目盘内的绝对路径",
    )
    print(build(args.manifest, args.out, args.action == "verify"))


if __name__ == "__main__":
    main()
