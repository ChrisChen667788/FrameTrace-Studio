"""Compare five cold Cycles cut tests to the original sealed footage via the saved OCIO view."""

import argparse
import json
import subprocess
from pathlib import Path

from frametrace.cg_negative import grade, open_linear, view_pixels
from frametrace.cg_proof import plan_for, prefix
from frametrace.cg_render import checked_volume, digest, read, write
from frametrace.fusion import CUTS, NAMES, moment, sha, shutter_for
from tools.cg_grade import verify
from tools.cg_pickups import review

# One balance per camera. These are exploratory settings, not measurements.
STUDY = (
    (0.08, (1.04, 1, 0.95), 0.94),
    (0.12, (1.035, 1, 0.965), 0.97),
    (0.18, (1.02, 1, 0.96), 1.03),
    (0.12, (1.03, 1, 0.97), 1.01),
    (0.15, (1.025, 1, 0.975), 1.03),
    (0.08, (1.04, 1, 0.95), 0.94),
)


def settings(row, n, variant):
    shot = moment(n)[0]
    if (
        row["frame"] != n
        or row["camera"] != NAMES[shot]
        or row["gamma"] != 1
        or row["view"] != "AgX"
        or row["display"] != "sRGB"
    ):
        raise ValueError("监看机位或曲线不匹配")
    delta, gains, sat = STUDY[shot] if variant else (0, (1, 1, 1), 1)
    return {"ev": row["ev"] + delta, "gains": gains, "saturation": sat}


def save(raw, monitor, n, config, dest, variant):
    import numpy as np
    from PIL import Image

    ctrl = settings(monitor, n, variant)
    arr, t = view_pixels(
        grade(raw, **ctrl), config, monitor["display"], monitor["view"], monitor["look"]
    )
    y = arr @ np.array([0.2126, 0.7152, 0.0722], dtype="f")
    with dest.open("xb") as f:
        Image.fromarray(arr).save(f, format="PNG")
    return {
        "name": dest.name,
        "sha": sha(dest),
        "ctrl": ctrl,
        "transform": t,
        "luma": round(float(y.mean()), 2),
        "p": np.percentile(y, [1, 50, 99]).round(2).tolist(),
        "dark": round(float(np.mean(y <= 5)) * 100, 3),
        "white": round(float(np.mean(y >= 250)) * 100, 3),
    }


def within_shot(result):
    """Compare pairs from the same camera. Never bridge a cut."""
    if len(result) != 20:
        raise ValueError("切点样本不足")
    pairs = []
    for k, n in enumerate(CUTS[1:]):
        for side in (0, 2):
            a, b = result[k * 4 + side : k * 4 + side + 2]
            if (a["frame"], b["frame"]) != (n - 2 + side, n - 1 + side) or a[
                "camera"
            ] != b["camera"]:
                raise ValueError("禁止跨机位或错序比较")
            pairs.append(
                {
                    "frames": [a["frame"], b["frame"]],
                    "camera": a["camera"],
                    "delta": {
                        v: round(abs(a[v]["luma"] - b[v]["luma"]), 3)
                        for v in ("a", "b")
                    },
                }
            )
    return pairs


def make(queue, project, monitor, config, folders, dest, end):
    cfg = plan_for(queue, project)
    rows, clips = prefix(queue, cfg, end)
    m = read(monitor)
    if m["blend"] != cfg["blend"] or len(m["frames"]) != 20:
        raise ValueError("监看参数与工程不匹配")
    dest.mkdir(mode=0o700)
    edges, _ = review(queue, project, dest, end, {}, both_sides=True)
    alerts = {k["cut"]: [] for k in edges["cuts"]}
    for edge in edges["cuts"]:
        report = edge["original"]
        if report["flags"] or report["native"]["review"]:
            alerts[edge["cut"]].append(
                f"F{report['frame']} 邻帧亮度 {report['luma'][0]:.1f} → {report['luma'][1]:.1f}，{len(report['native']['tiles'])} 个原始亮度分区报警，待复验。"
            )
    result = []
    profile = None
    for i, (n, folder) in enumerate(zip(CUTS[1:], folders, strict=True)):
        doc = verify(folder)
        job = read(folder / "native/input.json")
        if profile is None:
            profile = (job["samples"], job["denoise"])
        if (
            any(job[k] != cfg[k] for k in ("map", "physics", "blend"))
            or (job["first"], job["last"], job["width"]) != (n - 2, n + 1, 320)
            or profile not in ((2, False), (16, True), (32, True))
            or (job["samples"], job["denoise"]) != profile
        ):
            raise ValueError("样张与原片不匹配")
        for j, f in enumerate(range(n - 2, n + 2)):
            frame = m["frames"][4 * i + j]
            meta = read(folder / f"native/{f:04}.json")
            if meta["persistent"] or abs(meta["shutter"] - shutter_for(f)) > 1e-5:
                raise ValueError("需切点缓存隔离和原始快门")
            raw, h = open_linear(folder / f"archive/{f:04}.exr")
            if h["ftFrame"] != f:
                raise ValueError("错帧")
            item = {
                "frame": f,
                "camera": frame["camera"],
                "source": doc["native"][j]["sha256"],
                "a": save(raw, frame, f, config, dest / f"{f}-a.png", False),
                "b": save(raw, frame, f, config, dest / f"{f}-b.png", True),
            }
            if f <= end:
                k = next(idx for idx, (a, b) in enumerate(cfg["ranges"]) if a <= f <= b)
                name, h = clips[k]
                a, _b = cfg["ranges"][k]
                original = queue / name
                thumb = dest / f"{f}-master.png"
                subprocess.run(
                    [
                        "nice",
                        "-n",
                        "15",
                        "ffmpeg",
                        "-v",
                        "error",
                        "-xerror",
                        "-nostdin",
                        "-n",
                        "-threads",
                        "1",
                        "-filter_threads",
                        "1",
                        "-i",
                        original,
                        "-vf",
                        f"select=eq(n\\,{f - a}),scale=480:270:flags=area",
                        "-frames:v",
                        "1",
                        "-threads",
                        "1",
                        thumb,
                    ],
                    check=True,
                )
                if (
                    sha(original) != h
                    or rows[f - 1]["camera"] != frame["camera"]
                    or abs(rows[f - 1]["exposure"] - frame["ev"]) > 0.00001
                ):
                    raise ValueError("原片或曝光变动")
                item["master"] = {"name": thumb.name, "sha": sha(thumb), "clip": h}
            if j == 1:
                item["issue"] = " ".join(alerts.get(n - 1, []))
            result.append(item)
    packet = {
        "job": cfg["job"],
        "prefix": end,
        "samples": profile[0],
        "denoise": profile[1],
        "frames": result,
        "pairs": within_shot(result),
        "id": digest(result),
        "signed_off": False,
    }
    write(dest / "proof.json", packet)
    data = json.dumps(packet, ensure_ascii=False, allow_nan=False).replace(
        "<", "\\u003c"
    )
    template = Path(__file__).with_suffix(".html").read_text()
    (dest / "index.html").write_text(template.replace("/*JSON*/", data))
    return packet


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for field in ("queue", "project", "monitor", "config", "dest"):
        p.add_argument(field, type=Path)
    p.add_argument("folders", nargs=5, type=Path)
    p.add_argument("--end", type=int, required=True)
    o = p.parse_args()
    home = checked_volume()
    if (
        not home
        or any(
            x.resolve() != x or home / "render" not in x.parents
            for x in [o.queue, *o.folders]
        )
        or any(
            x.resolve() != x or home / "projects" not in x.parents
            for x in [o.project, o.monitor, o.dest]
        )
    ):
        raise ValueError("请使用当前工程盘")
    d = make(**vars(o))
    print(d["id"])
    for item in d["frames"]:
        print(
            item["frame"],
            item["camera"],
            item["a"]["luma"],
            item["b"]["luma"],
            item["a"]["dark"],
            item["a"]["white"],
        )


if __name__ == "__main__":
    main()
