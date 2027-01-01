"""Camera-level, reversible colour trials against local visual references. No shader fitting."""

import argparse
import shutil
from pathlib import Path
from statistics import median

from frametrace.cg_negative import grade, open_linear, view_pixels
from frametrace.cg_render import checked_volume, digest, read, write
from frametrace.fusion import sha
from tools.cg_trials import settings


def boxes(photo, width, height):
    w, h = photo["size"]
    rects = []
    for r in photo["regions"]:
        x, y, u, v = r["box"]
        if not (0 <= x < u <= w and 0 <= y < v <= h):
            raise ValueError("取样框异常")
        rects.append(
            (
                round(x * width / w),
                round(y * height / h),
                round(u * width / w),
                round(v * height / h),
            )
        )
    if len(rects) != 3:
        raise ValueError("需要三个样区")
    return rects


def measure(rgb, rects):
    import numpy as np

    used = np.zeros(rgb.shape[:2], bool)
    values = []
    for x, y, u, v in rects:
        part = rgb[y:v, x:u]
        free = ~used[y:v, x:u]
        if int(free.sum()) < 128:
            raise ValueError("独立像素不足")
        used[y:v, x:u] = True
        red, _green, blue = np.median(part[free], axis=0)
        values.append(round(float(red - blue), 2))
    return values


def choose(candidates, reference):
    # Never tune on the last box. Prefer the smaller movement for ties.
    def error(v, n):
        return abs(median(v[:n]) - median(reference[:n]))

    best = min(candidates, key=lambda k: (error(candidates[k], 2), abs(k)))
    return {
        "step": best,
        "baseline": candidates[0],
        "candidate": candidates[best],
        "reference": reference,
        "fit_error": [error(candidates[v], 2) for v in (0, best)],
        "check_error": [abs(candidates[v][2] - reference[2]) for v in (0, best)],
    }


def make(review, proof, monitor, cold, config, dest):
    import numpy as np
    from PIL import Image, ImageOps

    doc = read(review / "evidence.json")
    p = read(proof)
    if (
        p["id"] != digest(p["frames"])
        or doc["job"] != p["job"]
        or p["samples"] != 16
        or not p["denoise"]
    ):
        raise ValueError("试片与现场清单不符")
    params = read(monitor)
    if read(cold / "native/input.json")["blend"] != params["blend"]:
        raise ValueError("装配版本不符")
    blocks = []
    result = []
    dest.mkdir(mode=0o700)
    for i, n, label in [(0, 239, "筒壳"), (2, 241, "主电机")]:
        ref, master = doc["photos"][i : i + 2]
        src = review / ref["name"]
        if (
            src.parent != review
            or src.is_symlink()
            or sha(src) != ref["sha256"]
            or master["frame"] != n
            or master["sha256"] != p["frames"][i]["master"]["sha"]
        ):
            raise ValueError("取样依据已变化")
        with Image.open(src) as f:
            pixels = np.asarray(ImageOps.exif_transpose(f).convert("RGB"))
            target = measure(pixels, boxes(ref, pixels.shape[1], pixels.shape[0]))
        shutil.copyfile(src, dest / f"{n}-site.jpg")
        trial = cold / f"archive/{n:04}.exr"
        frame = params["frames"][i]
        m = p["frames"][i]
        if m["source"] != sha(trial) or m["a"]["transform"]["config_sha256"] != sha(
            config
        ):
            raise ValueError("底片或显示变换已变化")
        raw, header = open_linear(trial)
        if header["ftFrame"] != n:
            raise ValueError("底片帧序错误")
        rects = boxes(master, raw.shape[1], raw.shape[0])

        def view(step, frame=frame, n=n, raw=raw):
            ctrl = settings(frame, n, False)
            ctrl["gains"] = [1 + step / 100, 1, 1 - step / 100]
            return view_pixels(
                grade(raw, **ctrl),
                config,
                frame["display"],
                frame["view"],
                frame["look"],
            )[0]

        candidates = {k: measure(view(k), rects) for k in range(-12, 13, 2)}
        row = choose(candidates, target)
        step = row["step"]
        err0, err1 = row["check_error"]
        row.update(
            frame=n, component=label, source=sha(src), proof=m["source"], rects=rects
        )
        for k, suffix in [(0, "base"), (step, "trial")]:
            png = dest / f"{n}-{suffix}.png"
            Image.fromarray(view(k)).save(png)
            row[suffix + "_sha"] = sha(png)
        if row["base_sha"] != m["a"]["sha"]:
            raise ValueError("原色监看未复现")
        result.append(row)
        blocks.append(f'''<article><h2>{label}　<small>F{n}</small></h2><div class="grid">
        <figure><img src="{n}-site.jpg" alt="现场参考"><figcaption>现场参考</figcaption></figure>
        <figure><img src="{n}-base.png" alt="工程原色"><figcaption>原色 · AgX</figcaption></figure>
        <figure><img src="{n}-trial.png" alt="镜头试调"><figcaption>试调 · 红 {step:+d}%　蓝 {-step:+d}%</figcaption></figure></div>
        <p>第三个样区的红蓝通道差距从 {err0:g} 变为 {err1:g}。{"本样区更接近参考图。" if err1 < err0 else "该方向未改善，保留工程原色。"}</p></article>''')
    receipt = {
        "job": doc["job"],
        "proof": p["id"],
        "regions": result,
        "calibrated": False,
        "signed_off": False,
    }
    write(dest / "balance.json", receipt)
    page = (
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>现场参考 · 分镜试调</title><style>
    body{background:#101314;color:#e8ecef;max-width:1280px;font:16px/1.65 system-ui;margin:32px auto;padding:0 4vw}a{color:#aed6ee}
    article{border-top:1px solid #475159}.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}p,figcaption{color:#b5c1cb}img{width:100%;display:block;aspect-ratio:16/9;object-fit:contain;background:black}figure{margin:0}small{font:15px monospace;color:#e4b47b}@media(max-width:760px){.grid{grid-template-columns:1fr}}</style>
    <small>FRAMETRACE　/　FIELD REFERENCE</small><h1>现场参考与分镜试调</h1>
    <p>前两个样区选择红、蓝通道增益。第三个样区去除重叠像素后，单独核对红蓝差值与现场的距离，数值越小越接近。试调作用于整幅监看图，同一机位的其他部件也会受影响。</p>
    """
        + "".join(blocks)
        + """<p>参考图拍摄角度、曝光和灯光不同。两张试算图为 320 × 180、16 采样降噪，仅作观感比较。没有色卡，无法据此确定真实漆面或金属属性。未改动原片或工程。</p><a href="balance.json">逐框数据</a></html>"""
    )
    (dest / "index.html").write_text(page)
    return receipt


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for f in ("review", "proof", "monitor", "cold", "config", "dest"):
        p.add_argument(f, type=Path)
    a = p.parse_args()
    base = checked_volume()
    if (
        not base
        or any(
            x.resolve() != x or base / "projects" not in x.parents
            for x in (a.review, a.proof, a.monitor, a.dest)
        )
        or a.cold.resolve() != a.cold
        or base / "render" not in a.cold.parents
    ):
        raise ValueError("请使用已核实的工作盘")
    for row in make(**vars(a))["regions"]:
        print(row["component"], row["step"], row["check_error"])


if __name__ == "__main__":
    main()
