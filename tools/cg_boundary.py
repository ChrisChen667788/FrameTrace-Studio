"""Isolated low-resolution Cycles shutter comparison; never save the source scene.

In a separate Blender background process pass -- PROJECT_PLAN NEW_DIAG_DIRECTORY [isolated|warm|cold|end].
Use four fresh, CPU-only processes with --background --factory-startup --disable-autoexec
and -t 1. For each use a fresh folder under the same independent working directory,
named probe, warm, cold or end respectively. Leave active queue files untouched.
Run python -B -m tools.cg_boundary compare QUEUE DIRECTORY to audit all 11 probes.
This is not a patch renderer. To keep the original zero-shutter policy while preventing
reuse across a motion-blur toggle, start a fresh process for each group from isolate()
on a future, separate queue. Never mix 2-sample diagnostics into the final frames.
"""

import hashlib
import itertools
import json
import os
import shutil
import sys
import time
from pathlib import Path


def checksum(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write(path, value):
    with path.open("x") as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)


def state(sc, frame):
    sc.frame_set(frame)
    drum = sc.objects["Mill.Drum"]
    shell = [
        o
        for o in drum.children
        if o.name.startswith(("筒体名义", "筒壁")) and not o.hide_render
    ]
    return {
        "frame": frame,
        "camera": sc.camera.data.name,
        "exposure": sc.view_settings.exposure,
        "angle": drum.rotation_euler.x,
        "visible": [
            (o.name, o.active_material.name if o.active_material else None)
            for o in shell
        ],
        "lights": sum(
            o.data.energy for o in sc.objects if o.type == "LIGHT" and not o.hide_render
        ),
    }


def rays(sc):
    """Compare the two closest surfaces of the shell along actual camera rays."""
    import bpy
    from mathutils import Vector

    deps = bpy.context.evaluated_depsgraph_get()
    eye = sc.camera.matrix_world.translation.copy()
    shell = []
    for ob in sc.objects["Mill.Drum"].children:
        if not ob.hide_render and ob.name.startswith(("筒体名义", "筒壁", "筒衬")):
            obj = ob.evaluated_get(deps)
            mx = obj.matrix_world.copy()
            inv = mx.inverted()
            shell.append((obj, mx, inv @ eye, inv.to_3x3()))
    observations = []
    for x in (-2, -1, 1, 2):
        for z in (-1, 0, 1):
            target = Vector((x, 2, 3.35 + z))
            ray = (target - eye).normalized()
            hits = []
            for obj, matrix, origin, inv in shell:
                hit, point, norm, face = obj.ray_cast(origin, inv @ ray)
                if hit:
                    hits.append(
                        {
                            "mesh": obj.name,
                            "distance": (matrix @ point - eye).length,
                            "face": face,
                            "incidence": (matrix.to_3x3() @ norm)
                            .normalized()
                            .dot(-ray),
                        }
                    )
            hits.sort(key=lambda h: h["distance"])
            observations.append({"target": [x, z], "hits": hits[:3]})
    return observations


def configuration(strategy):
    regular = [(f"f{f}", f, 0.36, "CENTER") for f in (238, 239)]
    if strategy == "isolated":
        return False, [("off", 240, 0.0, "CENTER"), ("trailing", 240, 0.36, "END")]
    if strategy in ("warm", "cold", "end"):
        last = (0.36, "END") if strategy == "end" else (0.0, "CENTER")
        return strategy != "cold", regular + [("f240", 240, *last)]
    raise ValueError("unexpected test strategy")


def probe(plan, folder, strategy="isolated"):
    import bpy

    orig = Path(bpy.data.filepath)
    cfg = json.loads(plan.read_bytes())
    sc = bpy.context.scene
    r = sc.render
    if (
        orig.is_symlink()
        or plan.is_symlink()
        or checksum(orig) != cfg["blend"]
        or sc.get("ft_map") != cfg["map"]
        or sc.get("ft_source") != cfg["physics"]
        or r.fps != 24
        or r.fps_base != 1
        or r.engine != "CYCLES"
        or bpy.data.libraries
        or bpy.utils.blend_paths(absolute=True, packed=False)
    ):
        raise ValueError("unexpected scene or external assets")
    if (
        folder.exists()
        or folder.is_symlink()
        or folder.parent.resolve() != folder.parent
        or folder.parent.stat().st_dev != orig.stat().st_dev
        or plan.parent.resolve() in folder.parents
        or orig.parent.resolve() in folder.parents
    ):
        raise ValueError("use a new project-volume folder away from the queue")
    if shutil.disk_usage(folder.parent).free < 4 * 1024**3:
        raise OSError("insufficient reserve")
    folder.mkdir(mode=0o700)
    sc.cycles.device = "CPU"
    r.threads_mode = "FIXED"
    r.threads = 1
    sc.cycles.samples = 2
    sc.cycles.seed = 17
    sc.cycles.use_animated_seed = False
    sc.cycles.use_denoising = True
    sc.cycles.denoiser = "OPENIMAGEDENOISE"
    if hasattr(sc.cycles, "denoising_use_gpu"):
        sc.cycles.denoising_use_gpu = False
    sc.cycles.use_adaptive_sampling = False
    r.use_compositing = False
    r.use_sequencer = False
    r.use_persistent_data, takes = configuration(strategy)
    r.use_border = False
    r.resolution_percentage = 100
    r.resolution_x = 320
    r.resolution_y = 180
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGB"
    r.image_settings.color_depth = "8"
    r.use_overwrite = False
    r.film_transparent = False
    states = [state(sc, f) for f in (238, 239, 240)]
    report = {
        "job": cfg["job"],
        "original": cfg["blend"],
        "state": states,
        "rays": rays(sc),
        "version": bpy.app.version_string,
    }
    write(folder / "state.json", report)
    if (
        sc.camera.data.name != "floor"
        or sc.frame_current != 240
        or not sc.camera.data.dof.use_dof
    ):
        raise ValueError("unexpected camera")
    for name, frame, shutter, timing in takes:
        if (folder / "PAUSE").exists() or folder.stat().st_dev != orig.stat().st_dev:
            raise ValueError("pause or volume changed")
        path = folder / (name + ".png")
        sc.frame_set(frame)
        r.motion_blur_shutter = shutter
        r.use_motion_blur = shutter > 0
        if r.motion_blur_position != timing:
            r.motion_blur_position = timing
        r.filepath = str(path)
        start = time.monotonic()
        if (
            sc.cycles.device != "CPU"
            or r.threads != 1
            or bpy.ops.render.render(write_still=True) != {"FINISHED"}
        ):
            raise RuntimeError("CPU probe interrupted")
        write(
            path.with_suffix(".json"),
            {
                "frame": sc.frame_current,
                "job": cfg["job"],
                "camera": sc.camera.data.name,
                "exposure": sc.view_settings.exposure,
                "device": sc.cycles.device,
                "samples": sc.cycles.samples,
                "persistent": r.use_persistent_data,
                "blur": r.use_motion_blur,
                "shutter": r.motion_blur_shutter,
                "timing": r.motion_blur_position,
                "sha256": checksum(path),
                "seconds": round(time.monotonic() - start, 3),
                "signed_off": False,
            },
        )
    if checksum(orig) != cfg["blend"]:
        raise ValueError("master changed during comparison")


def isolate(frames):
    """Propose separate Blender processes. Do not submit, repair or alter a queue."""
    from frametrace.fusion import CUTS, LENGTH

    boundaries = set(CUTS) | {f - 1 for f in CUTS[1:]}
    if (
        not isinstance(frames, (list, tuple, range))
        or not frames
        or any(type(f) is not int or not 1 <= f <= LENGTH for f in frames)
        or any(b != a + 1 for a, b in itertools.pairwise(frames))
    ):
        raise ValueError("requires consecutive frames")
    out = []
    for f in frames:
        if f in boundaries or not out or out[-1][-1] in boundaries:
            out.append([])
        out[-1].append(f)
    return out


def measure(gray):
    """FFmpeg 8-bit display gray, not linear scene luminance or photometry."""
    if len(gray) != 320 * 180:
        raise ValueError("expected one complete frame")
    barrel = b"".join(gray[y * 320 + 90 : y * 320 + 231] for y in range(43, 108))
    side = b"".join(
        gray[y * 320 : y * 320 + 50] + gray[y * 320 + 270 : (y + 1) * 320]
        for y in range(180)
    )
    return {
        name: round(sum(data) / len(data), 3)
        for name, data in (("full", gray), ("barrel", barrel), ("sides", side))
    }


def local_drop(previous, current):
    # Specifically for F238–240's wide shot. Do not carry these rectangles across cuts.
    return (
        previous["barrel"] - current["barrel"] > 25
        and abs(previous["sides"] - current["sides"]) < 8
    )


def decode(p, h, n):
    import subprocess

    if p.is_symlink() or checksum(p) != h:
        raise ValueError("image input mismatch")
    raw = subprocess.run(
        [
            "nice",
            "-n",
            "10",
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-threads",
            "1",
            "-filter_threads",
            "1",
            "-i",
            str(p),
            "-an",
            "-frames:v",
            str(n + 1),
            "-vf",
            "scale=320:180:flags=area,format=gray",
            "-fps_mode",
            "passthrough",
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "pipe:1",
        ],
        check=True,
        timeout=30,
        capture_output=True,
    ).stdout
    size = 320 * 180
    if len(raw) != n * size or checksum(p) != h:
        raise ValueError("unexpected frame count or changed file")
    return [measure(raw[k * size : (k + 1) * size]) for k in range(n)]


def compare(queue, folder):
    from frametrace.cg_render import digest, read, receipt

    if (
        queue.resolve() == folder.resolve()
        or queue.resolve() in folder.resolve().parents
    ):
        raise ValueError("comparison folder must be outside the queue")
    cfg = read(queue / "plan.json")
    if cfg["job"] != digest({k: v for k, v in cfg.items() if k != "job"}):
        raise ValueError("plan changed")
    source = receipt(queue, cfg, [238, 239, 240])
    if not source:
        raise ValueError("no matching completed segment")
    for rec, (_, _, shutter, _) in zip(
        source["source"], configuration("warm")[1], strict=True
    ):
        if rec["camera"] != "floor" or not abs(rec["shutter"] - shutter) <= 1e-5:
            raise ValueError("source does not use the expected boundary policy")
    original = decode(queue / "0238-0240.mp4", source["clip"]["sha256"], 3)
    results = {"original": original}
    files = {}
    state = None
    for key in ("probe", "warm", "cold", "end"):
        root = folder / key
        current = read(root / "state.json")
        if (
            current["job"] != cfg["job"]
            or current["original"] != cfg["blend"]
            or (state and current != state)
        ):
            raise ValueError("source changed")
        state = current
        persistent, tests = configuration("isolated" if key == "probe" else key)
        rows = []
        for name, frame, shutter, timing in tests:
            meta = read(root / f"{name}.json")
            if (
                meta["frame"] != frame
                or meta["job"] != cfg["job"]
                or meta["device"] != "CPU"
                or meta["samples"] != 2
                or meta["camera"] != "floor"
                or meta["persistent"] is not persistent
                or meta["blur"] != (shutter > 0)
                or not abs(meta["shutter"] - shutter) <= 0.00001
                or meta["timing"] != timing
                or meta["exposure"] != state["state"][-1]["exposure"]
            ):
                raise ValueError("test settings mismatch")
            files[key + "/" + name] = meta["sha256"]
            rows.extend(decode(root / f"{name}.png", meta["sha256"], 1))
        results[key] = rows
    return {
        "schema": "ft.boundary.1",
        "job": cfg["job"],
        "source_clip": source["clip"]["sha256"],
        "source_luma": [r["luma"] for r in source["source"]],
        "source_exposure": [r["exposure"] for r in source["source"]],
        "probe_order": ["isolated-off", "isolated-trailing"],
        "frame_order": [238, 239, 240],
        "cpu_outputs": files,
        "luma_8bit": results,
        "barrel_box_xyxy": [90, 43, 231, 108],
        "side_columns_per_edge": 50,
        "local_drop": {
            key: local_drop(rows[-2], rows[-1])
            for key, rows in results.items()
            if len(rows) == 3
        },
        "suggested_groups": isolate([238, 239, 240]),
        "signed_off": False,
    }


def gallery(report):
    """Render a local comparison of already verified probes; all labels are task-specific."""
    if report.get("schema") != "ft.boundary.1" or report.get("signed_off") is not False:
        raise ValueError("unsupported diagnostic")
    groups = [
        (
            "warm",
            "复用缓存，关闭模糊",
            "延续前两帧缓存。第 240 帧的快门从 0.36 降至 0。",
        ),
        ("cold", "关闭缓存，关闭模糊", "沿用完全相同的帧序和快门，只关闭持久缓存。"),
        ("end", "复用缓存，单侧快门", "保持模糊开启，快门 0.36，曝光在第 240 帧结束。"),
    ]
    cards = []

    def label(row):
        return f"筒体 {row['barrel']:.1f}　两侧 {row['sides']:.1f}"

    data = report["luma_8bit"]
    for key, heading, description in groups:
        before, after = data[key][1:]
        alert = local_drop(before, after)
        badge = "局部突降" if alert else "未见同类突降"
        cards.append(f"""<article><small class="s{int(alert)}">{badge}</small>
        <h2>{heading}</h2><p>{description}</p>
        <img src="{key}/f239.png" width="320" height="180" alt="{heading}第 239 帧">
        <div>239　{label(before)}</div>
        <img src="{key}/f240.png" width="320" height="180" alt="{heading}第 240 帧">
        <div>240　{label(after)}</div></article>""")
    a, b = data["original"][1:]
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src 'self' file:">
    <title>镜证 · 第 240 帧对照</title>
    <style>
    body{{background:#101419;color:#edf3f6;font:16px/1.65 system-ui,sans-serif;margin:auto;padding:3vw;max-width:1140px}}
    h1{{font-size:clamp(22px,3vw,31px);margin:4px 0}} h2{{font-size:18px;margin:8px 0}}
    p{{color:#b9c4d0;margin:8px 0 20px}}section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(310px,100%),1fr));gap:14px}}
    article{{background:#1c232b;border:1px solid #303b49;border-radius:10px;padding:18px}}
    img{{display:block;width:100%;height:auto;margin-top:10px;border-radius:4px}}
    div{{font-variant-numeric:tabular-nums;color:#b8c7d4;font-size:14px;margin-top:6px}}
    b,small,a{{color:#7bdecd}}.s1{{color:#ffb48b}}footer{{margin-top:24px}}
    </style>
    <b>镜证　/　切镜诊断</b><h1>第 240 帧 · 筒体亮度对照</h1>
    <p>原精渲片缩至 320 × 180 后，前一帧与末帧的筒体灰度为 {a["barrel"]:.1f} → {b["barrel"]:.1f}，画面两侧为 {a["sides"]:.1f} → {b["sides"]:.1f}。以下三组均从同一工程的第 238 帧开始，使用 CPU 单线程，每像素 2 次采样。</p>
    <section>{"".join(cards)}</section>
    <footer>先看第一、二列。两者仅切换持久缓存。第三列改变了快门设置，适合独立复核运动表现。<p>灰度取 0–255，筒体取画面中部固定矩形，两侧各取 50 列。该区域只适用于这个镜头。诊断图不能替代原始 4K 成片，交付前须复渲并重审。</p>
    <a href="probe/off.png">查看独立零快门帧</a>　<a href="comparison.json">查看测量记录</a></footer></html>""".encode()


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:2] == ["compare"]:
        q, folder = map(Path, sys.argv[2:])
        report = compare(q, folder)
        write(folder / "comparison.json", report)
        with (folder / "index.html").open("xb") as f:
            f.write(gallery(report))
    else:
        args = sys.argv[sys.argv.index("--") + 1 :]
        probe(Path(args[0]), Path(args[1]), *args[2:])
