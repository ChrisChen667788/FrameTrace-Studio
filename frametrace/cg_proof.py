"""Read an immutable prefix of the Cycles queue without taking its write lock."""

import json
import subprocess
import tempfile
from pathlib import Path
from statistics import median

from .cg_render import RESERVE, call, digest, guard, inspect_video, read, receipt, write
from .fusion import CUTS, LENGTH, NAMES, moment, sha


def plan_for(queue, project):
    cfg = read(queue / "plan.json")
    if cfg["job"] != digest({k: v for k, v in cfg.items() if k != "job"}):
        raise ValueError("任务摘要有变化")
    for key, path in [
        ("blend", "work/湿磨装配-材质细化.blend"),
        ("map", "work/preview/frames.json"),
        ("physics", "physics/input.json"),
    ]:
        p = project / path
        if p.is_symlink() or sha(p) != cfg[key]:
            raise ValueError("任务与待审工程不一致")
    if cfg["fps"] != 24 or cfg["width"] != 3840 or cfg["preset"] not in ("uhd", "fine"):
        raise ValueError("需要 UHD 24 帧精渲任务")
    expected = 1
    for a, b in cfg["ranges"]:
        if a != expected or not a <= b < a + 24 or moment(a)[0] != moment(b)[0]:
            raise ValueError("分段不连续或跨切点")
        expected = b + 1
    if expected != LENGTH + 1:
        raise ValueError("不完整的帧计划")
    return cfg


def check_packets(data, n):
    (st,) = data["streams"]
    if (
        st["width"],
        st["height"],
        st["pix_fmt"],
        st["color_space"],
        st["r_frame_rate"],
    ) != (3840, 2160, "yuv444p10le", "bt709", "24/1"):
        raise ValueError("净片规格不符")
    packets = data["packets"]
    if len(packets) != n or any(
        not abs(float(x["pts_time"]) - i / 24) <= 1e-5
        or not abs(float(x["duration_time"]) - 1 / 24) <= 1e-5
        for i, x in enumerate(packets)
    ):
        raise ValueError("帧时间戳异常")


def verify_source(row, cfg, seen):
    shot = moment(row["frame"])[0]
    if (
        row["job"] != cfg["job"]
        or row["engine"] != "CYCLES"
        or row["camera"] != NAMES[shot]
        or row["width"] != cfg["width"]
        or row["spp_limit"] != cfg["spp"]
        or not all(0 < row[k] < 1e6 for k in ("focus_m", "lens_mm", "fstop", "seconds"))
        or not 0 <= row["luma"] <= 255
    ):
        raise ValueError("镜头、采样或原帧参数异常")
    if row["pixel"] in seen:
        raise ValueError("重复原帧")
    seen.add(row["pixel"])


def prefix(queue, cfg, requested=None):
    progress = read(queue / "status.json")
    if progress["job"] != cfg["job"] or progress["requested"] != LENGTH:
        raise ValueError("状态与工程不符")
    end = progress["verified"] if requested is None else requested
    if (
        type(end) != int
        or end > progress["verified"]
        or end not in {b for _, b in cfg["ranges"]}
    ):
        raise ValueError("仅可核对已封装的完整分段")
    records = []
    clips = []
    seen = set()
    for a, b in cfg["ranges"]:
        if b > end:
            break
        doc = receipt(queue, cfg, list(range(a, b + 1)))
        if not doc:
            raise ValueError("缺段")
        name = f"{a:04d}-{b:04d}.mp4"
        errors = doc["clip"]["luma_mae"]
        if len(errors) != b - a + 1 or not all(0 <= e <= 10 for e in errors):
            raise ValueError("缩略图误差超限")
        for row in doc["source"]:
            verify_source(row, cfg, seen)
            records.append(row)
        clips.append((name, doc["clip"]["sha256"]))
    return records, clips


def decode(queue, clips, records, folder):
    """Decode each clip on CPU, before and after digest checks. No live workspace writes."""
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        tmp = Path(tmp)
        listing = []
        for name, _ in clips:
            p = queue / name
            if p.is_symlink() or p.parent != queue:
                raise ValueError("片段路径异常")
            n = int(name[5:9]) - int(name[:4]) + 1
            check_packets(
                json.loads(
                    call(
                        [
                            "ffprobe",
                            "-v",
                            "error",
                            "-select_streams",
                            "v:0",
                            "-show_entries",
                            "packet=pts_time,duration_time:stream=width,height,pix_fmt,color_space,r_frame_rate",
                            "-of",
                            "json",
                            str(p),
                        ]
                    )
                ),
                n,
            )
            (tmp / name).symlink_to(p.resolve())
            listing.append(f"file '{name}'\n")
        path = tmp / "clips.ffconcat"
        path.write_text("".join(listing))
        args = [
            "nice",
            "-n",
            "15",
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-v",
            "error",
            "-xerror",
            "-threads",
            "2",
            "-filter_threads",
            "1",
            "-f",
            "concat",
            "-safe",
            "1",
            "-i",
            str(path),
        ]
        raw = call(
            [
                *args,
                "-an",
                "-fps_mode",
                "passthrough",
                "-vf",
                "scale=224:126:flags=area,format=gray",
                "-threads",
                "1",
                "-f",
                "rawvideo",
                "pipe:1",
            ]
        )
        if len(raw) != len(records) * 224 * 126:
            raise ValueError("解码帧数异常")
        if any(sha(queue / name) != h for name, h in clips):
            raise ValueError("复核中片段发生变化")
        return raw


def measure(raw, records):
    import numpy as np

    frames = np.frombuffer(raw, dtype=np.uint8).reshape((-1, 126, 224))
    results = []
    prev = None
    last_edge = None
    for row, pixels in zip(records, frames, strict=True):
        f = row["frame"]
        img = pixels.astype("float32")
        if f in CUTS:
            prev = None
            last_edge = None
        luma = float(img.mean())
        edge = float(
            (np.abs(np.diff(img, axis=1)).mean() + np.abs(np.diff(img, axis=0)).mean())
            / 2
        )
        dark = float(np.mean(img < 6))
        bright = float(np.mean(img > 249))
        flags = []
        if dark > 0.2 or bright > 0.1:
            flags.append("暗部或高光占比")
        if abs(luma - row["luma"]) > 10:
            flags.append("亮度偏离原帧")
        delta = None
        if prev is not None:
            delta = float(np.abs(img - prev).mean())
            if delta == 0:
                flags.append("缩略图重复")
            if delta > 24:
                flags.append("镜内跳变")
            if abs(luma - float(prev.mean())) > 6:
                flags.append("曝光跳变")
            if edge < last_edge * 0.60 and last_edge > 1:
                flags.append("细节骤降")
        results.append(
            {
                "frame": f,
                "luma": round(luma, 3),
                "edge": round(edge, 3),
                "motion": None if delta is None else round(delta, 3),
                "black_pct": round(dark * 100, 3),
                "white_pct": round(bright * 100, 3),
                "flags": flags,
            }
        )
        prev = img
        last_edge = edge
    return results


def summary(cfg, rows, results, clips):
    shots = []
    for i, start in enumerate(CUTS):
        group = results[start - 1 : start - 1 + 240]
        shots.append(
            {
                "name": NAMES[i],
                "first": start,
                "count": len(group),
                "flagged": [r["frame"] for r in group if r["flags"]],
                "peak_delta": max((r["motion"] or 0 for r in group), default=None),
                "max_black_pct": max((r["black_pct"] for r in group), default=None),
                "max_white_pct": max((r["white_pct"] for r in group), default=None),
            }
        )
    n = len(results)
    alerts = sum(bool(r["flags"]) for r in results)
    return {
        "schema": "ft.cycles.proof.1",
        "title": "精渲复验",
        "job": cfg["job"],
        "sealed": n,
        "total": LENGTH,
        "shots": shots,
        "clip_list_sha256": digest(clips),
        "frames": results,
        "signed_off": False,
        "metrics": {
            "逐帧解码": f"{n} / {LENGTH}",
            "媒体时长": f"{n / 24:.2f} 秒",
            "提示复查": f"{alerts} 帧",
            "单帧中位数": f"{median(r['seconds'] for r in rows):.1f} 秒",
        },
        "pending": (["剩余镜头尚未完成"] if n < LENGTH else [])
        + ["需人工全分辨率复审，缩略图无法排除局部纹理问题"],
    }


def proxy(queue, clips, records, folder):
    count = len(records)
    dest = folder / "cycles.mp4"
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        tmp = Path(tmp)
        names = []
        for name, h in clips:
            if sha(queue / name) != h:
                raise ValueError("片段已被替换")
            (tmp / name).symlink_to((queue / name).resolve())
            names.append(f"file '{name}'\n")
        listing = tmp / "clips.txt"
        listing.write_text("".join(names))
        subprocess.run(
            [
                "nice",
                "-n",
                "15",
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-n",
                "-xerror",
                "-threads",
                "2",
                "-filter_threads",
                "1",
                "-f",
                "concat",
                "-safe",
                "1",
                "-i",
                str(listing),
                "-an",
                "-vf",
                "scale=1920:1080:flags=lanczos,format=yuv420p",
                "-fps_mode",
                "passthrough",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-crf",
                "15",
                "-preset",
                "veryfast",
                "-movflags",
                "faststart",
                str(dest),
            ],
            check=True,
        )
        video = inspect_video(dest, 1920, count, "yuv420p")
        if any(sha(queue / name) != h for name, h in clips):
            raise ValueError("代理生成时源文件变化")
        return video | {"sha256": sha(dest)}


def audit(queue, project, dest, end=None, make_proxy=False):
    cfg = plan_for(queue, project)
    records, clips = prefix(queue, cfg, end)
    guard(dest.parent, RESERVE + 1024**3, dest.parent.stat().st_dev)
    dest.mkdir(mode=0o700)
    raw = decode(queue, clips, records, dest)
    result = summary(cfg, records, measure(raw, records), clips)
    if make_proxy:
        result["proxy"] = proxy(queue, clips, records, dest)
    write(dest / "proof.json", result)
    return result
