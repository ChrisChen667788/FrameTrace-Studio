"""Check, start, pause, resume and inspect one foreground Blender job on the configured project volume."""

import argparse
import json
import os
import re
import shutil
from pathlib import Path

from frametrace.cg_render import (
    PRESETS,
    RESERVE,
    checked_volume,
    estimate,
    read,
    receipt,
    recipe,
    run,
)


def scope(name):
    root = checked_volume()
    if not root or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,75}", name):
        raise ValueError("需要已配置的外盘和新任务名")
    out = root / "render" / name
    if out.is_symlink() or out.resolve() != out:
        raise ValueError("无效输出目录")
    return root, out


def report(path):
    cfg = read(path / "plan.json")
    progress = read(path / "status.json")
    done = []
    for a, b in cfg["ranges"]:
        record = receipt(path, cfg, list(range(a, b + 1)))
        if record:
            done.extend(record["source"])
    staged = sorted((path / "staging").glob("????.json"))
    return {
        "state": progress["state"],
        "profile": cfg["preset"],
        "sealed": len(done),
        "in_staging": len(staged),
        "verified_seconds": len(done) / 24,
        "signed_off": False,
        "actual_render_s": round(sum(v["seconds"] for v in done), 2),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["plan", "start", "resume", "pause", "report"])
    p.add_argument("name")
    p.add_argument("--source", type=Path)
    p.add_argument("--sha256")
    p.add_argument("--profile", choices=PRESETS, default="uhd")
    p.add_argument("--first", type=int, default=1)
    p.add_argument("--last", type=int, default=1440)
    p.add_argument("--chunk", type=int, default=12)
    p.add_argument("--frame-cost", type=float, help="同规格实测单帧秒数，仅用于预估")
    p.add_argument("--blender", default="blender")
    a = p.parse_args()
    root, out = scope(a.name)
    if a.action == "pause":
        if not (out / "plan.json").is_file():
            p.error("未找到该任务")
        (out / "PAUSE").touch()
        print("将在当前帧完成后暂停")
        return
    if a.action == "report":
        print(json.dumps(report(out)))
        return
    if not a.source or not a.sha256:
        p.error("需要可信工程和预先核对的 SHA-256")
    src = a.source.resolve(strict=True)
    if not src.is_relative_to(root / "projects"):
        p.error("必须使用外盘项目")
    scene = src / "work/湿磨装配-材质细化.blend"
    if scene.is_symlink() or scene.resolve() != scene:
        p.error("不接受工程重定向")
    cfg = recipe(scene, src, a.sha256, a.profile, a.first, a.last, a.chunk)
    if a.action == "plan":
        print(
            json.dumps(
                {
                    "name": a.name,
                    "job": cfg["job"],
                    "disk_free_bytes": shutil.disk_usage(root).free,
                    "reserve": RESERVE,
                    "chunks": len(cfg["ranges"]),
                    "estimate": estimate(
                        a.last - a.first + 1, cfg["width"], [a.frame_cost]
                    )
                    if a.frame_cost
                    else None,
                }
            )
        )
        return
    if a.action == "resume":
        if cfg != read(out / "plan.json"):
            p.error("工程或参数已更改")
    elif out.exists():
        p.error("已存在的任务须明确 resume")
    blender = shutil.which(a.blender)
    if not blender:
        p.error("找不到 Blender")
    os.environ["TMPDIR"] = str(root / "tmp")
    print(json.dumps({"job": cfg["job"], "name": a.name}), flush=True)
    run(out, scene, blender, cfg, resume=a.action == "resume")
    print(json.dumps(report(out)))


if __name__ == "__main__":
    main()
