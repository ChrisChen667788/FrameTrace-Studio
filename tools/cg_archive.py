"""CPU-only linear capture and verification. An existing H.264 segment is never used as a negative."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from frametrace.cg_negative import (
    budget,
    check_sequence,
    hash_pixels,
    open_linear,
    proof_strip,
    store_linear,
)
from frametrace.cg_render import RESERVE, checked_volume, digest, guard, read, write
from frametrace.fusion import NAMES, moment, sha


def plan(project, dest, expected, first, last, width, samples, free, denoise=False):
    moment(first)
    moment(last)
    if (
        first > last
        or width not in (320, 640, 1920, 3840)
        or type(samples) != int
        or not 1 <= samples <= 512
    ):
        raise ValueError("无效的帧区间或质量设置")
    original = project / "work/湿磨装配-材质细化.blend"
    if original.is_symlink() or sha(original) != expected:
        raise ValueError("工程版本不符")
    size = budget(width, width * 9 // 16, last - first + 1, free)
    # Native files and separately tagged archive each occupy a full frame set.
    size["two_copies_bytes"] = 2 * size["required_free_bytes"] - RESERVE
    job = {
        "width": width,
        "height": width * 9 // 16,
        "first": first,
        "last": last,
        "device": dest.parent.stat().st_dev,
        "floor": RESERVE + width**2 * 20,
        "blend": expected,
        "physics": sha(project / "physics/input.json"),
        "map": sha(project / "work/preview/frames.json"),
        "samples": samples,
        "denoise": denoise,
        "driver": sha(Path(__file__).with_name("blender_cg_archive.py")),
    }
    return job | {"id": digest(job)}, size


def import_native(native, dest, job):
    dest.mkdir()
    rows = []
    for frame in range(job["first"], job["last"] + 1):
        src = native / f"{frame:04}.exr"
        log = read(src.with_suffix(".json"))
        if (
            log["job"] != job["id"]
            or log["native"] != sha(src)
            or log["camera"] != NAMES[moment(frame)[0]]
            or log["engine"] != "CYCLES"
            or log["frame"] != frame
            or log["samples"] != job["samples"]
            or log["device"] != "CPU"
        ):
            raise ValueError("EXR 来源回执不完整")
        values, h = open_linear(src, tagged=False)
        if (
            h.get("colorInteropID") != "lin_rec709_scene"
            or int(h["Frame"]) != frame
            or h["Camera"].split()[-1] != log["camera"]
            or int(h["cycles.ViewLayer.samples"]) != job["samples"]
        ):
            raise ValueError("文件内机位、采样或场景线性色域与交付单不匹配")
        if values.shape != (job["height"], job["width"], 4):
            raise ValueError("源画幅不符")
        info = store_linear(dest / src.name, values, frame, job["id"])
        if info["pixel"] != hash_pixels(values):
            raise ValueError("逐值回读错误")
        rows.append(info | {"native": log["native"]})
    write(dest / "records.json", rows)
    result = check_sequence(dest, job["first"], job["last"], job["id"])
    write(dest / "index.json", result)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("plan", "cpu"))
    p.add_argument("project", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--expected", required=True)
    p.add_argument(
        "--volume-profile", type=Path, help="单独校验的 EXR 目标卷，不切换工作盘"
    )
    p.add_argument("--first", type=int, default=1)
    p.add_argument("--last", type=int, default=1440)
    p.add_argument("--width", type=int, default=3840)
    p.add_argument("--samples", type=int, default=32)
    p.add_argument("--blender", default="blender")
    p.add_argument("--config", type=Path)
    p.add_argument("--denoise", action="store_true")
    p.add_argument("--ev", type=float, default=0)
    opt = p.parse_args()
    root = checked_volume()
    dest = opt.dest.resolve()
    if root and root / "projects" not in opt.project.resolve().parents:
        p.error("来源须为已核对的工作盘工程")
    if opt.volume_profile:
        from frametrace.cg_reel import bound

        if not root or root / "projects" not in opt.volume_profile.resolve().parents:
            p.error("卷绑定须来自工作盘项目")
        archive_root, device = bound(opt.volume_profile)
        if (
            dest.parent != archive_root
            or opt.dest != dest
            or dest.parent.stat().st_dev != device
        ):
            p.error("EXR 目标与登记卷不符")
    elif root and root / "render" not in dest.parents:
        p.error("未绑定独立底片卷，请在项目盘内渲染")
    job, size = plan(
        opt.project,
        dest,
        opt.expected,
        opt.first,
        opt.last,
        opt.width,
        opt.samples,
        shutil.disk_usage(dest.parent).free,
        opt.denoise,
    )
    print(json.dumps(size))
    if opt.action == "plan":
        return
    guard(dest.parent, size["two_copies_bytes"], job["device"])
    dest.mkdir(mode=0o700)
    native = dest / "native"
    native.mkdir()
    write(native / "input.json", job)
    with (dest / "cpu.log").open("xb") as log:
        subprocess.run(
            [
                "nice",
                "-n",
                "17",
                opt.blender,
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                opt.project / "work/湿磨装配-材质细化.blend",
                "-t",
                "1",
                "--python-exit-code",
                "2",
                "-P",
                Path(__file__).with_name("blender_cg_archive.py"),
                "--",
                native,
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    if opt.volume_profile and bound(opt.volume_profile) != (archive_root, device):
        raise ValueError("底片介质变化")
    result = import_native(native, dest / "archive", job)
    if opt.config:
        proof_strip(
            dest / "archive" / f"{job['first']:04}.exr",
            opt.config,
            dest / "look",
            {"ev": opt.ev},
        )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
